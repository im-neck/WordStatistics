from pathlib import Path
from shutil import disk_usage
from tempfile import NamedTemporaryFile


class InsufficientStorageError(RuntimeError):
    """Raised when the temp directory does not have enough free space."""


def ensure_temp_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_free_space(path: Path, min_free_space_bytes: int) -> None:
    free_space = disk_usage(path).free

    if free_space < min_free_space_bytes:
        raise InsufficientStorageError(
            "Недостаточно свободного места для обработки файла. Повторите запрос позже."
        )


def create_temp_file_path(directory: Path, suffix: str) -> Path:
    ensure_temp_dir(directory)

    with NamedTemporaryFile(delete=False, suffix=suffix, dir=directory) as temp_file:
        return Path(temp_file.name)
