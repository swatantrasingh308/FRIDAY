"""
Intelligent Priority & Resource-Aware Process Scheduler for F.R.I.D.A.Y..

Schedules background/tool jobs by priority (HIGH > NORMAL > LOW) while
observing live CPU, RAM, and battery constraints so low-priority background
work never steals responsiveness from voice interaction or UI rendering.
"""

from __future__ import annotations

import heapq
import itertools
import threading
import time
from concurrent.futures import Future
from typing import Any, Callable

import psutil

PRIORITY_HIGH = 0
PRIORITY_NORMAL = 1
PRIORITY_LOW = 2


class IntelligentScheduler:
    def __init__(self, max_workers: int = 4) -> None:
        self._max_workers = max(2, min(12, int(max_workers)))
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._heap: list[tuple[int, float, int, dict[str, Any]]] = []
        self._seq = itertools.count()
        self._active_keys: set[str] = set()
        self._running = True
        self._completed = 0
        self._deferred = 0
        self._failed = 0
        self._cpu_limit = 85.0
        self._ram_limit = 88.0
        self._policy = "balanced"  # balanced | latency_first | throughput
        self._workers: list[threading.Thread] = []
        for idx in range(self._max_workers):
            t = threading.Thread(target=self._worker_loop, daemon=True, name=f"FridaySched-{idx}")
            t.start()
            self._workers.append(t)

    def _system_is_busy(self) -> bool:
        try:
            cpu = float(psutil.cpu_percent(interval=None))
            ram = float(psutil.virtual_memory().percent)
            if cpu >= self._cpu_limit or ram >= self._ram_limit:
                return True
        except Exception:
            pass
        return False

    def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        priority: int = PRIORITY_NORMAL,
        task_key: str = "",
        delay_sec: float = 0.0,
        **kwargs: Any,
    ) -> Future:
        fut: Future = Future()
        key = (task_key or "").strip()
        with self._cv:
            if not self._running:
                fut.set_exception(RuntimeError("Scheduler stopped"))
                return fut
            if key and key in self._active_keys:
                fut.set_result(None)
                return fut
            if key:
                self._active_keys.add(key)
            run_at = time.monotonic() + max(0.0, float(delay_sec))
            item = {
                "fn": fn,
                "args": args,
                "kwargs": kwargs,
                "future": fut,
                "key": key,
                "priority": int(priority),
            }
            heapq.heappush(self._heap, (int(priority), run_at, next(self._seq), item))
            self._cv.notify()
        return fut

    def _worker_loop(self) -> None:
        while True:
            item: dict[str, Any] | None = None
            with self._cv:
                while self._running:
                    if not self._heap:
                        self._cv.wait(timeout=0.5)
                        continue
                    prio, run_at, seq, cand = self._heap[0]
                    now = time.monotonic()
                    if run_at > now:
                        self._cv.wait(timeout=min(0.5, run_at - now))
                        continue
                    # Defer LOW-priority background jobs briefly when host is saturated
                    if prio >= PRIORITY_LOW and self._system_is_busy():
                        heapq.heappop(self._heap)
                        self._deferred += 1
                        heapq.heappush(self._heap, (prio, now + 0.5, seq, cand))
                        self._cv.wait(timeout=0.5)
                        continue
                    heapq.heappop(self._heap)
                    item = cand
                    break
                if not self._running and item is None:
                    return

            if item is None:
                continue
            fut: Future = item["future"]
            if fut.set_running_or_notify_cancel():
                try:
                    res = item["fn"](*item["args"], **item["kwargs"])
                    fut.set_result(res)
                    with self._lock:
                        self._completed += 1
                except BaseException as exc:
                    fut.set_exception(exc)
                    with self._lock:
                        self._failed += 1
            if item["key"]:
                with self._lock:
                    self._active_keys.discard(item["key"])

    def set_balancing_policy(self, policy: str) -> str:
        """Dynamically balance CPU/RAM headroom thresholds (#51)."""
        p = str(policy or "balanced").strip().lower()
        with self._lock:
            if p == "latency_first":
                self._cpu_limit, self._ram_limit, self._policy = 70.0, 80.0, p
            elif p == "throughput":
                self._cpu_limit, self._ram_limit, self._policy = 93.0, 93.0, p
            else:
                self._cpu_limit, self._ram_limit, self._policy = 85.0, 88.0, "balanced"
            return self._policy

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "workers": len(self._workers),
                "queued": len(self._heap),
                "completed": self._completed,
                "deferred_for_load": self._deferred,
                "failed": self._failed,
                "policy": self._policy,
                "cpu_limit": self._cpu_limit,
                "ram_limit": self._ram_limit,
            }

    def shutdown(self, wait: bool = False) -> None:
        with self._cv:
            self._running = False
            self._cv.notify_all()
        if wait:
            for t in self._workers:
                t.join(timeout=1.0)


_SCHED: IntelligentScheduler | None = None
_SCHED_LOCK = threading.Lock()


def get_scheduler() -> IntelligentScheduler:
    global _SCHED
    with _SCHED_LOCK:
        if _SCHED is None:
            _SCHED = IntelligentScheduler()
        return _SCHED
