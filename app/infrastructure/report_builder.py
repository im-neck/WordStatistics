import codecs
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
import sqlite3

import xlsxwriter

from app.core.storage import create_temp_file_path, ensure_free_space


READ_CHUNK_SIZE = 1024 * 1024
EXCEL_CELL_CHAR_LIMIT = 32_767
DB_COMMIT_EVERY_LINES = 1_000
NORMAL_FORM_CACHE_SIZE = 200_000
SUPPORTED_ENCODINGS = ("utf-8-sig", "cp1251")
WORD_CONNECTORS = {"-", "'"}
_MORPH_ANALYZER = None


@dataclass(slots=True)
class _ParserState:
    line_count: int = 0
    current_line_has_data: bool = False
    current_line_counts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    current_token_chars: list[str] = field(default_factory=list)
    pending_connector: str = ""
    previous_was_cr: bool = False
    lines_since_commit: int = 0


class _LineCountsSerializer:
    def __init__(self, normal_form: str, line_count: int) -> None:
        self._normal_form = normal_form
        self._line_count = line_count
        self._next_line_index = 0
        self._parts: list[str] = []
        self._current_length = 0

    def add(self, line_index: int, count: int) -> None:
        while self._next_line_index < line_index:
            self._append_value("0")
            self._next_line_index += 1

        self._append_value(str(count))
        self._next_line_index += 1

    def finish(self) -> str:
        while self._next_line_index < self._line_count:
            self._append_value("0")
            self._next_line_index += 1

        return "".join(self._parts)

    def _append_value(self, value: str) -> None:
        added_length = len(value) if self._current_length == 0 else len(value) + 1

        if self._current_length + added_length > EXCEL_CELL_CHAR_LIMIT:
            raise ValueError(
                f"Для словоформы '{self._normal_form}' значение по строкам "
                f"превышает лимит Excel в {EXCEL_CELL_CHAR_LIMIT} символов."
            )

        if self._current_length != 0:
            self._parts.append(",")

        self._parts.append(value)
        self._current_length += added_length


def initialize_worker() -> None:
    global _MORPH_ANALYZER

    if _MORPH_ANALYZER is None:
        from pymorphy3 import MorphAnalyzer

        _MORPH_ANALYZER = MorphAnalyzer()


def build_report_file(
    source_path: Path,
    report_path: Path,
    temp_dir: Path,
    min_free_space_bytes: int,
) -> None:
    initialize_worker()
    encoding = _detect_encoding(source_path)
    ensure_free_space(temp_dir, min_free_space_bytes)
    db_path = create_temp_file_path(temp_dir, ".sqlite3")

    try:
        with sqlite3.connect(db_path) as connection:
            _prepare_database(connection)
            line_count = _collect_statistics(source_path, connection, encoding)
            _write_report(report_path, connection, line_count, temp_dir, min_free_space_bytes)
    finally:
        db_path.unlink(missing_ok=True)


def _detect_encoding(source_path: Path) -> str:
    for encoding in SUPPORTED_ENCODINGS:
        if _can_decode_entire_file(source_path, encoding):
            return encoding

    raise UnicodeDecodeError(
        "unknown",
        b"",
        0,
        1,
        "Text file encoding is not supported.",
    )


def _can_decode_entire_file(source_path: Path, encoding: str) -> bool:
    decoder = codecs.getincrementaldecoder(encoding)()

    try:
        with source_path.open("rb") as source:
            while chunk := source.read(READ_CHUNK_SIZE):
                decoder.decode(chunk)

        decoder.decode(b"", final=True)
        return True
    except UnicodeDecodeError:
        return False


def _prepare_database(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA journal_mode = MEMORY")
    connection.execute("PRAGMA synchronous = OFF")
    connection.execute("PRAGMA temp_store = MEMORY")

    connection.execute(
        """
        CREATE TABLE word_totals (
            normal_form TEXT PRIMARY KEY,
            total_count INTEGER NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE line_counts (
            normal_form TEXT NOT NULL,
            line_index INTEGER NOT NULL,
            count INTEGER NOT NULL,
            PRIMARY KEY (normal_form, line_index)
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_line_counts_word
        ON line_counts (normal_form, line_index)
        """
    )


def _collect_statistics(
    source_path: Path,
    connection: sqlite3.Connection,
    encoding: str,
) -> int:
    state = _ParserState()
    connection.execute("BEGIN")

    decoder = codecs.getincrementaldecoder(encoding)()

    with source_path.open("rb") as source:
        while chunk := source.read(READ_CHUNK_SIZE):
            decoded_chunk = decoder.decode(chunk)
            _consume_decoded_chunk(decoded_chunk, state, connection)

    tail = decoder.decode(b"", final=True)
    if tail:
        _consume_decoded_chunk(tail, state, connection)

    _flush_token(state)

    if state.current_line_has_data or state.current_line_counts:
        _flush_line(state, connection)

    connection.commit()
    return state.line_count


def _consume_decoded_chunk(
    chunk: str,
    state: _ParserState,
    connection: sqlite3.Connection,
) -> None:
    for char in chunk:
        if char == "\n":
            _flush_token(state)

            if state.previous_was_cr:
                state.previous_was_cr = False
                continue

            _flush_line(state, connection)
            continue

        if char == "\r":
            _flush_token(state)
            _flush_line(state, connection)
            state.previous_was_cr = True
            continue

        state.previous_was_cr = False
        state.current_line_has_data = True

        if char.isalpha():
            if state.pending_connector and state.current_token_chars:
                state.current_token_chars.append(state.pending_connector)
                state.pending_connector = ""

            state.current_token_chars.append(char)
            continue

        if char in WORD_CONNECTORS and state.current_token_chars:
            state.pending_connector = char
            continue

        _flush_token(state)


def _flush_token(state: _ParserState) -> None:
    if not state.current_token_chars:
        state.pending_connector = ""
        return

    token = "".join(state.current_token_chars)
    state.current_line_counts[_normalize_word(token)] += 1
    state.current_token_chars.clear()
    state.pending_connector = ""


def _flush_line(state: _ParserState, connection: sqlite3.Connection) -> None:
    _store_line_counts(connection, state.line_count, state.current_line_counts)

    state.line_count += 1
    state.lines_since_commit += 1
    state.current_line_counts.clear()
    state.current_line_has_data = False
    state.previous_was_cr = False

    if state.lines_since_commit >= DB_COMMIT_EVERY_LINES:
        connection.commit()
        connection.execute("BEGIN")
        state.lines_since_commit = 0


def _store_line_counts(
    connection: sqlite3.Connection,
    line_index: int,
    line_counts: dict[str, int],
) -> None:
    if not line_counts:
        return

    connection.executemany(
        """
        INSERT INTO word_totals (normal_form, total_count)
        VALUES (?, ?)
        ON CONFLICT(normal_form) DO UPDATE SET
            total_count = total_count + excluded.total_count
        """,
        line_counts.items(),
    )
    connection.executemany(
        """
        INSERT INTO line_counts (normal_form, line_index, count)
        VALUES (?, ?, ?)
        """,
        (
            (normal_form, line_index, count)
            for normal_form, count in line_counts.items()
        ),
    )


def _normalize_word(token: str) -> str:
    return _normalize_lower_token(token.lower())


@lru_cache(maxsize=NORMAL_FORM_CACHE_SIZE)
def _normalize_lower_token(token: str) -> str:
    initialize_worker()
    parsed = _MORPH_ANALYZER.parse(token)
    return parsed[0].normal_form if parsed else token


def _write_report(
    report_path: Path,
    connection: sqlite3.Connection,
    line_count: int,
    temp_dir: Path,
    min_free_space_bytes: int,
) -> None:
    ensure_free_space(temp_dir, min_free_space_bytes)
    workbook = xlsxwriter.Workbook(
        report_path,
        {"constant_memory": True},
    )

    try:
        worksheet = workbook.add_worksheet("report")

        worksheet.write_row(
            0,
            0,
            [
                "словоформа",
                "кол-во во всем документе",
                "кол-во словоформ в каждой строке",
            ],
        )

        totals_cursor = connection.execute(
            """
            SELECT normal_form, total_count
            FROM word_totals
            ORDER BY normal_form
            """
        )
        counts_cursor = connection.execute(
            """
            SELECT normal_form, line_index, count
            FROM line_counts
            ORDER BY normal_form, line_index
            """
        )
        next_count = counts_cursor.fetchone()

        for row_index, (normal_form, total_count) in enumerate(totals_cursor, start=1):
            serializer = _LineCountsSerializer(normal_form, line_count)

            while next_count is not None and next_count[0] == normal_form:
                _, line_index, count = next_count
                serializer.add(line_index, count)
                next_count = counts_cursor.fetchone()

            ensure_free_space(temp_dir, min_free_space_bytes)
            serialized_counts = serializer.finish()
            worksheet.write_string(row_index, 0, normal_form)
            worksheet.write_number(row_index, 1, total_count)
            worksheet.write_string(row_index, 2, serialized_counts)
    finally:
        workbook.close()
