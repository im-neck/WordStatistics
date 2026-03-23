from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    processing_workers: int = max(1, int(os.getenv("REPORT_PROCESSING_WORKERS", "2")))
    processing_slots: int = max(1, int(os.getenv("REPORT_PROCESSING_SLOTS", "2")))
    temp_dir: Path = Path(
        os.getenv("REPORT_TEMP_DIR", ".tmp/report-export")
    ).resolve()
    min_free_space_bytes: int = max(
        0,
        int(os.getenv("REPORT_MIN_FREE_SPACE_BYTES", str(512 * 1024 * 1024))),
    )


settings = Settings()
