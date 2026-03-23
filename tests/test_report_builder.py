from pathlib import Path
from tempfile import NamedTemporaryFile
import zipfile

import pytest

from app.infrastructure import report_builder


def test_build_report_file_creates_expected_rows() -> None:
    with NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as source:
        source.write("Житель домом дома\n")
        source.write("жителем Дом дома\n")
        source.write("ого какой крутой разработчик писал этот код \n")
        source.write("вау какой крутой код получился супер\n")
        source.write("разработчик разработчику разработчиками\n")

        source_path = Path(source.name)

    with NamedTemporaryFile(delete=False, suffix=".xlsx") as target:
        report_path = Path(target.name)

    report_builder.build_report_file(
        source_path,
        report_path,
        report_path.parent,
        0,
    )

    with zipfile.ZipFile(report_path) as workbook:
        sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")

    assert "житель" in sheet
    assert "дом" in sheet
    assert "разработчик" in sheet
    assert "крутой" in sheet
    assert "код" in sheet
    assert "0,0,1,1,0" in sheet
    assert "0,0,1,0,3" in sheet
    assert "1,1,0,0,0" in sheet
    assert "2,2,0,0,0" in sheet



def test_build_report_file_handles_tokens_split_between_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(report_builder, "READ_CHUNK_SIZE", 7)

    with NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as source:
        source.write("Житель жителем дом\n")
        source_path = Path(source.name)

    with NamedTemporaryFile(delete=False, suffix=".xlsx") as target:
        report_path = Path(target.name)

    report_builder.build_report_file(
        source_path,
        report_path,
        report_path.parent,
        0,
    )

    with zipfile.ZipFile(report_path) as workbook:
        sheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")

    assert "житель" in sheet
    assert "<v>2</v>" in sheet
    assert "2,1" not in sheet


def test_build_report_file_raises_when_excel_cell_limit_is_exceeded() -> None:
    with NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as source:
        source.write("житель\n")
        source.write("\n" * 20_000)
        source_path = Path(source.name)

    with NamedTemporaryFile(delete=False, suffix=".xlsx") as target:
        report_path = Path(target.name)

    with pytest.raises(ValueError, match="превышает лимит Excel"):
        report_builder.build_report_file(
            source_path,
            report_path,
            report_path.parent,
            0,
        )
