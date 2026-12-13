"""Single-threaded background incremental indexer (polls mounts periodically)."""
from __future__ import annotations

import threading
from typing import Any, Callable

from .config import BG_POLL_SECONDS
from .db import DocDatabase


class BackgroundIndexer:
    def __init__(
        self,
        db: DocDatabase,
        get_mounts: Callable[[], list[dict[str, Any]]],
        poll_interval: float = BG_POLL_SECONDS,
    ):
        self.db = db
        self.get_mounts = get_mounts
        self.poll_interval = max(10.0, float(poll_interval))
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._running = False
        self._force_next = False
        self._progress = {"done": 0, "total": 0, "current": ""}
        self._last_stats: dict[str, Any] = {}
        self._last_error: str = ""

    def start(self, initial_scan: bool = True) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop,
                args=(initial_scan,),
                name="docvault-indexer",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def trigger_now(self, force: bool = False) -> None:
        with self._lock:
            if force:
                self._force_next = True
        self._wake.set()

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "progress": dict(self._progress),
                "lastStats": dict(self._last_stats),
                "lastError": self._last_error,
                "pollSeconds": self.poll_interval,
            }

    def _run_once(self, force: bool = False) -> None:
        with self._lock:
            self._running = True
            self._last_error = ""
            self._progress = {"done": 0, "total": 0, "current": ""}

        def on_prog(done: int, total: int, cur_path: str) -> None:
            with self._lock:
                self._progress = {"done": done, "total": total, "current": cur_path}

        try:
            mounts = self.get_mounts()
            stats = self.db.sync_mounts(mounts, force=force, progress_cb=on_prog)
            with self._lock:
                self._last_stats = stats
        except Exception as exc:
            with self._lock:
                self._last_error = str(exc)
        finally:
            with self._lock:
                self._running = False

    def _loop(self, initial_scan: bool) -> None:
        if initial_scan and not self._stop.is_set():
            # Brief delay so HTTP listener binds first
            if not self._stop.wait(1.0):
                self._run_once(force=False)
        while not self._stop.is_set():
            self._wake.wait(self.poll_interval)
            self._wake.clear()
            if self._stop.is_set():
                break
            with self._lock:
                force = self._force_next
                self._force_next = False
            self._run_once(force=force)
