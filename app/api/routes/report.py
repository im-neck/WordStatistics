import asyncio
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.core.limits import ReportProcessingLimiter
from app.core.storage import (
    InsufficientStorageError,
    create_temp_file_path,
    ensure_free_space,
)
from app.infrastructure.report_builder import build_report_file

router = APIRouter(prefix="/public/report", tags=["report"])

UPLOAD_CHUNK_SIZE = 1024 * 1024


@router.post("/export")
async def export_report(
    request: Request,
    file: UploadFile = File(...),
) -> FileResponse:
    limiter = _get_report_limiter(request)
    temp_dir = _get_temp_dir(request)
    min_free_space_bytes = _get_min_free_space_bytes(request)

    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="У загруженного файла должно быть имя.",
        )

    if not limiter.try_acquire():
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Сервис занят обработкой других больших файлов. Повторите запрос позже.",
        )

    upload_path: Path | None = None
    report_path: Path | None = None
    download_name = _build_download_name(file.filename)

    try:
        ensure_free_space(temp_dir, min_free_space_bytes)
        upload_path = await _persist_upload(file, temp_dir, min_free_space_bytes)
        report_path = _create_temp_report_path(temp_dir, min_free_space_bytes)
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            limiter.executor,
            build_report_file,
            upload_path,
            report_path,
            temp_dir,
            min_free_space_bytes,
        )
    except InsufficientStorageError as exc:
        if report_path is not None:
            report_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=str(exc),
        ) from exc
    except UnicodeDecodeError as exc:
        if report_path is not None:
            report_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Кодировка текстового файла не поддерживается.",
        ) from exc
    except ValueError as exc:
        if report_path is not None:
            report_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Не удалось сформировать отчет: {exc}",
        ) from exc
    except Exception:
        if report_path is not None:
            report_path.unlink(missing_ok=True)
        raise
    finally:
        await file.close()
        if upload_path is not None:
            upload_path.unlink(missing_ok=True)
        limiter.release()

    return FileResponse(
        path=report_path,
        filename=download_name,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        background=BackgroundTask(_cleanup_file, report_path),
    )


async def _persist_upload(
    file: UploadFile,
    temp_dir: Path,
    min_free_space_bytes: int,
) -> Path:
    suffix = Path(file.filename or "report.txt").suffix or ".txt"
    temp_path = create_temp_file_path(temp_dir, suffix)

    with temp_path.open("wb") as temp_file:
        ensure_free_space(temp_dir, min_free_space_bytes)

        while chunk := await file.read(UPLOAD_CHUNK_SIZE):
            ensure_free_space(temp_dir, min_free_space_bytes)
            temp_file.write(chunk)

    return temp_path


def _cleanup_file(path: Path) -> None:
    path.unlink(missing_ok=True)


def _get_report_limiter(request: Request) -> ReportProcessingLimiter:
    return request.app.state.report_limiter


def _create_temp_report_path(temp_dir: Path, min_free_space_bytes: int) -> Path:
    ensure_free_space(temp_dir, min_free_space_bytes)
    return create_temp_file_path(temp_dir, ".xlsx")


def _build_download_name(original_filename: str) -> str:
    return f"{Path(original_filename).stem or 'report'}_report.xlsx"


def _get_temp_dir(request: Request) -> Path:
    return request.app.state.report_temp_dir


def _get_min_free_space_bytes(request: Request) -> int:
    return request.app.state.report_min_free_space_bytes
