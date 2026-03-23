from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from multiprocessing import get_context
from threading import BoundedSemaphore

from app.infrastructure.report_builder import initialize_worker


class ReportProcessingLimiter:
    def __init__(self, max_workers: int, max_slots: int) -> None:
        if max_slots < max_workers:
            max_slots = max_workers

        self._slots = BoundedSemaphore(value=max_slots)
        self._executor = self._build_executor(max_workers)

    @property
    def executor(self) -> Executor:
        return self._executor

    def try_acquire(self) -> bool:
        return self._slots.acquire(blocking=False)

    def release(self) -> None:
        try:
            self._slots.release()
        except ValueError:
            pass

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

    @staticmethod
    def _build_executor(max_workers: int) -> Executor:
        try:
            return ProcessPoolExecutor(
                max_workers=max_workers,
                mp_context=get_context("spawn"),
                initializer=initialize_worker,
            )
        except (NotImplementedError, PermissionError):
            return ThreadPoolExecutor(
                max_workers=max_workers,
                initializer=initialize_worker,
            )
