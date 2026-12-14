"""Unified background task queue for Facebook and Discord actions.

One worker thread drains a FIFO queue, mirroring the legacy Tkinter worker:
tasks run one at a time, further submissions queue behind the running one,
``cancel()`` drops queued tasks and flags the running one, and a
shutdown-when-done toggle fires once the queue empties.

Worker callables receive no arguments; capture everything they need in a
closure (including ``browser.driver`` read at run time). Long-running loops
should call :meth:`TaskRunner.raise_if_cancelled` between steps.

``on_success`` callables run on the GUI thread with the task result, and
``success_status`` (a string or ``callable(result) -> str``) updates the
top-bar status text.
"""

from __future__ import annotations

import queue
import threading
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal, Slot

_SENTINEL = None


class TaskRunner(QObject):
    """Serialises background jobs and reports queue/status changes."""

    started = Signal(str)  # task label
    finished = Signal(str, bool, str)  # label, ok, status message
    queue_changed = Signal(list, str)  # pending labels, current label ("" if none)
    status_changed = Signal(str)  # free-form status text for the top bar
    shutdown_ready = Signal()  # queue drained while shutdown-when-done is armed

    _dispatch_success = Signal(object, object)  # on_success callable, result

    def __init__(self, log_bus=None, parent=None) -> None:
        super().__init__(parent)
        self.log_bus = log_bus
        self._queue: queue.Queue = queue.Queue()
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._current_label = ""
        self._labels: list[str] = []  # pending labels, mirrors _queue contents
        self.cancel_event = threading.Event()
        self._shutdown_when_done = False
        self._closed = False
        self._dispatch_success.connect(self._run_success_callback)

    # ------------------------------------------------------------------ API
    @property
    def current_label(self) -> str:
        return self._current_label

    @property
    def pending_labels(self) -> list[str]:
        with self._lock:
            return list(self._labels)

    @property
    def is_busy(self) -> bool:
        return bool(self._current_label or self.pending_labels)

    @property
    def shutdown_when_done(self) -> bool:
        return self._shutdown_when_done

    def set_shutdown_when_done(self, enabled: bool) -> None:
        self._shutdown_when_done = bool(enabled)

    def set_status(self, message: str) -> None:
        self.status_changed.emit(str(message))

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise RuntimeError("Task cancelled by user.")

    def submit(
        self,
        label: str,
        function: Callable[[], Any],
        *,
        success_status: str | Callable[[Any], str] | None = None,
        on_success: Callable[[Any], None] | None = None,
        requires_browser: bool = True,
    ) -> bool:
        """Queue ``function``; returns False once the runner is shut down."""
        if self._closed:
            return False
        task = (label, function, success_status, on_success, requires_browser)
        with self._lock:
            self._queue.put(task)
            self._labels.append(label)
            self._emit_queue_changed_locked()
            worker = self._worker
            if worker is None or not worker.is_alive():
                self._worker = threading.Thread(
                    target=self._worker_loop, name="social-toolkit-tasks", daemon=True
                )
                worker = self._worker
                worker.start()
        return True

    def cancel(self) -> None:
        """Drop queued tasks and flag the running task for cancellation."""
        if not self.is_busy:
            return
        self.cancel_event.set()
        dropped = 0
        with self._lock:
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is _SENTINEL:
                    # Keep the worker's exit sentinel; re-queue it below.
                    continue
                self._queue.task_done()
                dropped += 1
            self._labels.clear()
            self._emit_queue_changed_locked()
            if self._closed and self._worker is not None:
                self._queue.put(_SENTINEL)
        self.set_status("Cancelling...")
        self._log("Cancellation requested. The current browser step will finish safely.")
        if dropped:
            self._log(f"Removed {dropped} queued task(s).")

    def shutdown(self) -> None:
        """Stop the worker after the current task; called on app close."""
        self._closed = True
        self.cancel_event.set()
        with self._lock:
            dropped = 0
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is not _SENTINEL:
                    self._queue.task_done()
                    dropped += 1
            self._labels.clear()
            self._emit_queue_changed_locked()
            self._queue.put(_SENTINEL)
        if dropped:
            self._log(f"Dropped {dropped} queued task(s) on shutdown.")

    # ------------------------------------------------------------- internals
    def _log(self, message: str) -> None:
        if self.log_bus is not None:
            self.log_bus(message)

    def _emit_queue_changed_locked(self) -> None:
        # Called with _lock held; signals are queued connections, safe here.
        self.queue_changed.emit(list(self._labels), self._current_label)

    @Slot(object, object)
    def _run_success_callback(self, callback, result) -> None:
        try:
            callback(result)
        except Exception as exc:  # keep the GUI alive on callback errors
            self._log(f"ERROR in task callback: {exc}")

    def _pop_label_locked(self) -> None:
        if self._labels:
            self._labels.pop(0)

    def _worker_loop(self) -> None:
        while True:
            task = self._queue.get()
            try:
                if task is _SENTINEL:
                    return
                label, function, success_status, on_success, _needs_browser = task
                with self._lock:
                    self._pop_label_locked()
                    self._current_label = label
                    self._emit_queue_changed_locked()
                self.cancel_event.clear()
                self.set_status(f"Running: {label}")
                self._log(f"Starting: {label}")
                self.started.emit(label)
                ok = True
                try:
                    result = function()
                except Exception as exc:
                    ok = False
                    result = None
                    if self.cancel_event.is_set():
                        self._log("Task cancelled.")
                    else:
                        self._log(f"ERROR: {exc}")
                        traceback.print_exc()
                message = ""
                if self.cancel_event.is_set():
                    message = "Cancelled"
                    ok = False
                elif ok:
                    if callable(success_status):
                        try:
                            message = str(success_status(result))
                        except Exception:
                            message = "Completed"
                    else:
                        message = str(success_status or "Completed")
                else:
                    message = f"Failed: {label}"
                if ok and on_success is not None:
                    self._dispatch_success.emit(on_success, result)
                self.set_status(message)
                self.finished.emit(label, ok, message)
                fire_shutdown = False
                with self._lock:
                    self._current_label = ""
                    self._emit_queue_changed_locked()
                    if not self._labels and self._shutdown_when_done and not self._closed:
                        fire_shutdown = True
                if fire_shutdown:
                    self.shutdown_ready.emit()
            finally:
                self._queue.task_done()
