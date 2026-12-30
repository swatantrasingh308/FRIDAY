"""
Dedicated sample-aligned audio playback engine, per-turn telemetry, stateful
streaming resampler, and bounded RAM-only replay buffer for F.R.I.D.A.Y.

Design goals (from audio playback stability plan, Phases 1-4):
  * Zero per-chunk disk/console spam — summarized per-turn p50/p95/max metrics.
  * Never logs audio bytes, transcripts, API keys, tokens, or private device names.
  * Dedicated writer thread owns open/write/recover/close of the output stream.
  * Sample-aligned PCM buffer preserves odd-byte leftovers across network packets.
  * Turn-scoped cancellation prevents stale/cancelled audio from leaking into the
    next turn or after a reconnect.
  * Visual/FFT/viseme/echo work runs off the writer thread on a separate callback.
  * Bounded RAM-only replay buffer (disabled by default, max 20s) for neutral
    diagnostics without touching disk or recording the user's microphone.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np

SAMPLE_WIDTH = 2  # signed 16-bit little-endian mono PCM
MAX_REPLAY_SECONDS = 20.0
MAX_BUFFER_SECONDS = 60.0


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p
    lo = int(math.floor(k))
    hi = min(len(s) - 1, lo + 1)
    frac = k - lo
    return s[lo] + (s[hi] - s[lo]) * frac


def _fade_in_head_int16(data: bytes, fade_ms: float = 3.0, sample_rate: int = 24000) -> bytes:
    """Apply a tiny 3 ms fade-in ONLY on the first chunk after cancel/discontinuity."""
    n_bytes = len(data) & ~1
    if n_bytes < 4:
        return data[:n_bytes]
    arr = np.frombuffer(data[:n_bytes], dtype="<i2").astype(np.float32, copy=True)
    fade_len = min(arr.size, max(8, int(sample_rate * fade_ms / 1000.0)))
    ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
    arr[:fade_len] *= ramp
    return np.clip(arr, -32768, 32767).astype("<i2").tobytes()


@dataclass
class TurnAudioMetrics:
    """Privacy-safe per-turn timing and signal statistics (no audio or text)."""

    turn_id: int
    conn_gen: int
    device_index: Optional[int]
    host_api: str
    requested_rate: int
    actual_rate: int
    dtype: str = "int16"
    channels: int = 1
    reported_latency_ms: float = 0.0
    sdk_version: str = ""
    effective_voice: str = ""
    model: str = ""
    api_version: str = ""
    started_mono: float = field(default_factory=time.monotonic)
    last_arrival_mono: float = 0.0
    first_write_done: bool = False
    chunks_received: int = 0
    bytes_received: int = 0
    bytes_written: int = 0
    writes_count: int = 0
    underflows_idle: int = 0
    underflows_mid_speech: int = 0
    input_overflows: int = 0
    rebuffer_count: int = 0
    local_interrupts: int = 0
    server_interrupts: int = 0
    write_errors: int = 0
    dropped_stale_bytes: int = 0
    max_buffered_ms: float = 0.0
    min_buffered_ms_active: float = 1e9
    peak_abs: int = 0
    full_scale_samples: int = 0
    sum_sq: float = 0.0
    sample_count: int = 0
    inter_arrival_ms: list[float] = field(default_factory=list)
    write_wait_ms: list[float] = field(default_factory=list)
    write_ms: list[float] = field(default_factory=list)
    viseme_cost_ms: list[float] = field(default_factory=list)

    def note_arrival(self, n_bytes: int, now_mono: Optional[float] = None) -> None:
        now = time.monotonic() if now_mono is None else now_mono
        if self.last_arrival_mono > 0.0:
            self.inter_arrival_ms.append((now - self.last_arrival_mono) * 1000.0)
        self.last_arrival_mono = now
        self.chunks_received += 1
        self.bytes_received += n_bytes

    def note_pcm_stats(self, pcm_bytes: bytes) -> None:
        n = len(pcm_bytes) & ~1
        if n <= 0:
            return
        arr = np.frombuffer(pcm_bytes[:n], dtype="<i2")
        if arr.size == 0:
            return
        abs_arr = np.abs(arr.astype(np.int32))
        pk = int(abs_arr.max())
        if pk > self.peak_abs:
            self.peak_abs = pk
        self.full_scale_samples += int((abs_arr >= 32767).sum())
        f = arr.astype(np.float64)
        self.sum_sq += float(np.dot(f, f))
        self.sample_count += int(arr.size)

    def note_write(self, n_bytes: int, buffered_ms: float, wait_ms: float, dur_ms: float, underflow: bool) -> None:
        self.bytes_written += n_bytes
        self.writes_count += 1
        self.write_wait_ms.append(wait_ms)
        self.write_ms.append(dur_ms)
        if buffered_ms > self.max_buffered_ms:
            self.max_buffered_ms = buffered_ms
        if self.first_write_done:
            if buffered_ms < self.min_buffered_ms_active:
                self.min_buffered_ms_active = buffered_ms
            if underflow:
                self.underflows_mid_speech += 1
        else:
            self.first_write_done = True
            if underflow:
                self.underflows_idle += 1

    def rms(self) -> float:
        if self.sample_count <= 0:
            return 0.0
        return math.sqrt(self.sum_sq / self.sample_count)

    def summary_dict(self) -> dict:
        min_buf = 0.0 if self.min_buffered_ms_active >= 1e8 else round(self.min_buffered_ms_active, 1)
        return {
            "turn_id": self.turn_id,
            "conn_gen": self.conn_gen,
            "host_api": self.host_api,
            "device_index": self.device_index,
            "req_rate": self.requested_rate,
            "actual_rate": self.actual_rate,
            "lat_ms": round(self.reported_latency_ms, 1),
            "voice": self.effective_voice,
            "chunks": self.chunks_received,
            "bytes_in": self.bytes_received,
            "bytes_out": self.bytes_written,
            "writes": self.writes_count,
            "arrival_ms_p50_p95_max": [
                round(_pct(self.inter_arrival_ms, 0.50), 1),
                round(_pct(self.inter_arrival_ms, 0.95), 1),
                round(max(self.inter_arrival_ms, default=0.0), 1),
            ],
            "write_ms_p50_p95_max": [
                round(_pct(self.write_ms, 0.50), 1),
                round(_pct(self.write_ms, 0.95), 1),
                round(max(self.write_ms, default=0.0), 1),
            ],
            "wait_ms_p95": round(_pct(self.write_wait_ms, 0.95), 1),
            "buf_ms_min_max": [min_buf, round(self.max_buffered_ms, 1)],
            "underflows_idle": self.underflows_idle,
            "underflows_mid": self.underflows_mid_speech,
            "rebuffer": self.rebuffer_count,
            "input_overflows": self.input_overflows,
            "peak": self.peak_abs,
            "rms": round(self.rms(), 1),
            "clips": self.full_scale_samples,
            "local_int": self.local_interrupts,
            "server_int": self.server_interrupts,
            "dropped_stale": self.dropped_stale_bytes,
            "vis_ms_p95": round(_pct(self.viseme_cost_ms, 0.95), 1),
        }

    def format_summary(self) -> str:
        s = self.summary_dict()
        return (
            f"[AudioStats] turn={s['turn_id']} gen={s['conn_gen']} "
            f"api={s['host_api']} rate={s['req_rate']}->{s['actual_rate']}Hz "
            f"lat={s['lat_ms']}ms voice={s['voice']} "
            f"in={s['bytes_in']}B/{s['chunks']}c out={s['bytes_out']}B/{s['writes']}w "
            f"arr={s['arrival_ms_p50_p95_max']}ms wr={s['write_ms_p50_p95_max']}ms "
            f"buf={s['buf_ms_min_max']}ms uf={s['underflows_idle']}/{s['underflows_mid']} "
            f"reb={s['rebuffer']} ovf={s['input_overflows']} "
            f"pk={s['peak']} rms={s['rms']} clip={s['clips']} vis95={s['vis_ms_p95']}ms"
        )


class StreamingResampler:
    """
    Stateful streaming linear resampler for mono int16 PCM (e.g. 24 kHz -> 48 kHz).
    Preserves filter phase and last sample across arbitrary chunk boundaries.
    """

    def __init__(self, in_rate: int, out_rate: int) -> None:
        self.in_rate = int(in_rate)
        self.out_rate = int(out_rate)
        self.ratio = self.out_rate / max(1, self.in_rate)
        self._prev_sample: Optional[float] = None
        self._phase: float = 0.0

    def reset(self) -> None:
        self._prev_sample = None
        self._phase = 0.0

    def process(self, pcm_bytes: bytes) -> bytes:
        n_bytes = len(pcm_bytes) & ~1
        if n_bytes <= 0:
            return b""
        if self.in_rate == self.out_rate:
            return pcm_bytes[:n_bytes]

        x = np.frombuffer(pcm_bytes[:n_bytes], dtype="<i2").astype(np.float64)
        if x.size == 0:
            return b""

        if self._prev_sample is None:
            padded = x
            start_pos = 0.0
        else:
            padded = np.concatenate(([self._prev_sample], x))
            start_pos = 1.0 + self._phase

        step = self.in_rate / self.out_rate
        max_pos = float(padded.size - 1)
        if start_pos > max_pos:
            self._phase = start_pos - max_pos - 1.0
            self._prev_sample = float(x[-1])
            return b""

        count = int(math.floor((max_pos - start_pos) / step)) + 1
        # Keep fractional tail for exact continuity with next chunk
        if count <= 0:
            self._prev_sample = float(x[-1])
            return b""
        positions = start_pos + np.arange(count, dtype=np.float64) * step
        idx = np.floor(positions).astype(np.int64)
        frac = positions - idx
        idx_next = np.minimum(idx + 1, padded.size - 1)
        out = padded[idx] * (1.0 - frac) + padded[idx_next] * frac

        next_pos = start_pos + count * step
        self._phase = next_pos - (padded.size - 1) - 1.0
        self._prev_sample = float(x[-1])
        return np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()

    def flush(self) -> bytes:
        self.reset()
        return b""


class PcmFrameBuffer:
    """
    Thread-safe, sample-aligned byte FIFO for mono int16 PCM.
    Preserves odd-byte leftovers across packets so int16 framing never shifts.
    """

    def __init__(self, sample_rate: int = 24000, max_seconds: float = MAX_BUFFER_SECONDS) -> None:
        self.sample_rate = int(sample_rate)
        self.max_bytes = max(4096, int(self.sample_rate * SAMPLE_WIDTH * max_seconds)) & ~1
        self._buf = bytearray()
        self._carry = b""  # 0 or 1 byte awaiting its pair
        self._lock = threading.Lock()
        self._turn_ended = False
        self._total_pushed = 0
        self._total_popped = 0

    def push(self, data: bytes) -> tuple[int, bool]:
        """Append raw bytes, preserving odd-byte alignment. Returns (bytes_aligned, overflowed)."""
        if not data:
            return (0, False)
        with self._lock:
            combined = self._carry + data if self._carry else data
            usable = len(combined) & ~1
            self._carry = combined[usable:]
            if usable <= 0:
                return (0, False)
            overflowed = (len(self._buf) + usable) > self.max_bytes
            if overflowed:
                return (0, True)
            self._buf.extend(combined[:usable])
            self._total_pushed += usable
            return (usable, False)

    def pop(self, max_bytes: int, *, flush_partial: bool = False) -> bytes:
        """Pop up to `max_bytes` (even, sample-aligned). Waits for full block unless `flush_partial`."""
        want = int(max_bytes) & ~1
        if want <= 0:
            return b""
        with self._lock:
            avail = len(self._buf)
            if avail <= 0:
                return b""
            if avail < want and not (flush_partial or self._turn_ended):
                return b""
            take = min(avail, want) & ~1
            if take <= 0:
                return b""
            out = bytes(self._buf[:take])
            del self._buf[:take]
            self._total_popped += take
            return out

    def mark_turn_end(self) -> None:
        with self._lock:
            self._turn_ended = True

    def clear(self) -> int:
        with self._lock:
            dropped = len(self._buf)
            self._buf.clear()
            self._carry = b""
            self._turn_ended = False
            return dropped

    @property
    def buffered_bytes(self) -> int:
        with self._lock:
            return len(self._buf)

    @property
    def buffered_ms(self) -> float:
        return (self.buffered_bytes / max(1, self.sample_rate * SAMPLE_WIDTH)) * 1000.0

    @property
    def turn_ended(self) -> bool:
        with self._lock:
            return self._turn_ended


class RamReplayCapture:
    """Bounded RAM-only capture for neutral single-reply replay diagnostics."""

    def __init__(self, sample_rate: int = 24000, max_seconds: float = MAX_REPLAY_SECONDS) -> None:
        self.sample_rate = int(sample_rate)
        self.max_bytes = int(self.sample_rate * SAMPLE_WIDTH * max_seconds) & ~1
        self._enabled = False
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._carry = b""
        self._complete = False

    def arm(self) -> None:
        with self._lock:
            self._enabled = True
            self._buf.clear()
            self._carry = b""
            self._complete = False

    def feed(self, data: bytes) -> None:
        if not data:
            return
        with self._lock:
            if not self._enabled or len(self._buf) >= self.max_bytes:
                return
            combined = self._carry + data if self._carry else data
            usable = len(combined) & ~1
            self._carry = combined[usable:]
            room = self.max_bytes - len(self._buf)
            take = min(usable, room) & ~1
            if take > 0:
                self._buf.extend(combined[:take])

    def finish(self) -> None:
        with self._lock:
            self._complete = bool(self._buf)
            self._enabled = False

    def take_and_clear(self) -> bytes:
        with self._lock:
            out = bytes(self._buf)
            self._buf.clear()
            self._carry = b""
            self._enabled = False
            self._complete = False
            return out

    def clear(self) -> None:
        with self._lock:
            self._buf.clear()
            self._carry = b""
            self._enabled = False
            self._complete = False

    @property
    def armed(self) -> bool:
        with self._lock:
            return self._enabled

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._complete and bool(self._buf)


class DedicatedAudioWriter:
    """
    Dedicated blocking output writer thread with priming (jitter buffer),
    underflow/latency metrics, turn-scoped cancellation, optional streaming
    resampling, and decoupled visual/echo dispatch.
    """

    def __init__(
        self,
        stream_factory: Callable[[int, int], object],
        *,
        input_rate: int = 24000,
        output_rate: int = 24000,
        write_frames: int = 960,          # 40 ms at 24 kHz (halves GIL/driver contention vs 20 ms)
        prime_ms: float = 200.0,          # jitter reserve before starting a turn
        prime_timeout_ms: float = 450.0,  # bounded wait so stalled streams never hang
        rebuffer_ms: float = 140.0,       # refill target after sustained mid-speech stall
        adaptive_prime: bool = True,      # auto-tune prime cushion from rolling p95 arrival jitter
        starve_hysteresis_ms: float = 60.0,  # tolerate brief packet jitter without hard pause-reset
        max_buffer_seconds: float = MAX_BUFFER_SECONDS,
        on_played_batch: Optional[Callable[[bytes, float, int, int], None]] = None,
        on_speaking_change: Optional[Callable[[bool], None]] = None,
        on_turn_summary: Optional[Callable[[TurnAudioMetrics], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        host_api: str = "",
        device_index: Optional[int] = None,
        conn_gen: int = 0,
        sdk_version: str = "",
        effective_voice: str = "",
        model: str = "",
        api_version: str = "",
    ) -> None:
        self._stream_factory = stream_factory
        self.input_rate = int(input_rate)
        self.output_rate = int(output_rate)
        self.write_frames = max(128, int(write_frames))
        self.prime_ms = max(0.0, float(prime_ms))
        self.prime_timeout_ms = max(20.0, float(prime_timeout_ms))
        self.rebuffer_ms = max(0.0, float(rebuffer_ms))
        self.adaptive_prime = bool(adaptive_prime)
        self.starve_hysteresis_ms = max(0.0, float(starve_hysteresis_ms))
        self._effective_prime_ms = self.prime_ms
        self._recent_p95_arr_ms: deque[float] = deque(maxlen=6)
        self._starve_since: Optional[float] = None
        self._on_played_batch = on_played_batch
        self._on_speaking_change = on_speaking_change
        self._on_turn_summary = on_turn_summary
        self._on_error = on_error
        self._host_api = host_api
        self._device_index = device_index
        self._conn_gen = conn_gen
        self._sdk_version = sdk_version
        self._effective_voice = effective_voice
        self._model = model
        self._api_version = api_version

        self._resampler = (
            StreamingResampler(self.input_rate, self.output_rate)
            if self.input_rate != self.output_rate
            else None
        )
        self._buf = PcmFrameBuffer(sample_rate=self.input_rate, max_seconds=max_buffer_seconds)
        self._wake = threading.Condition()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stream = None
        self._reported_latency_ms = 0.0

        self._turn_id = 0
        self._cancelled_turns: set[int] = set()
        self._metrics: Optional[TurnAudioMetrics] = None
        self._primed = False
        self._prime_wait_since: Optional[float] = None
        self._speaking = False
        self._pending_fade = False
        self._play_cursor = 0.0
        self._replay = RamReplayCapture(sample_rate=self.input_rate)
        self._history: deque[dict] = deque(maxlen=25)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="friday-audio-writer", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        with self._wake:
            self._wake.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        self._close_stream()
        self._replay.clear()
        self._set_speaking(False)

    def _close_stream(self) -> None:
        st = self._stream
        self._stream = None
        if st is not None:
            try:
                st.stop()
            except Exception:
                pass
            try:
                st.close()
            except Exception:
                pass

    def _ensure_stream(self) -> bool:
        if self._stream is not None:
            return True
        try:
            st = self._stream_factory(self.output_rate, self.write_frames)
            self._stream = st
            try:
                lat = float(getattr(st, "latency", 0.0) or 0.0)
                if 0.0 < lat < 2.0:
                    self._reported_latency_ms = lat * 1000.0
            except Exception:
                pass
            return True
        except Exception as e:
            if self._on_error:
                self._on_error(f"Output stream open failed: {e}")
            return False

    def _set_speaking(self, val: bool) -> None:
        val = bool(val)
        if self._speaking == val:
            return
        self._speaking = val
        if self._on_speaking_change:
            try:
                self._on_speaking_change(val)
            except Exception:
                pass

    def _new_metrics(self, turn_id: int) -> TurnAudioMetrics:
        return TurnAudioMetrics(
            turn_id=turn_id,
            conn_gen=self._conn_gen,
            device_index=self._device_index,
            host_api=self._host_api,
            requested_rate=self.input_rate,
            actual_rate=self.output_rate,
            reported_latency_ms=self._reported_latency_ms,
            sdk_version=self._sdk_version,
            effective_voice=self._effective_voice,
            model=self._model,
            api_version=self._api_version,
        )

    def _finish_metrics(self) -> None:
        m = self._metrics
        self._metrics = None
        if m is not None and (m.chunks_received > 0 or m.writes_count > 0):
            self._history.append(m.summary_dict())
            # Adapt jitter buffer cleanly for next turn based on observed packet arrival jitter
            if self.adaptive_prime and self.prime_ms > 0.0 and m.inter_arrival_ms:
                p95_arr = _pct(m.inter_arrival_ms, 0.95)
                self._recent_p95_arr_ms.append(p95_arr)
                worst_recent = max(self._recent_p95_arr_ms)
                target = max(self.prime_ms, min(320.0, worst_recent * 1.25))
                if m.rebuffer_count > 0:
                    target = min(340.0, target + 40.0)
                self._effective_prime_ms = round(target, 1)
            if self._on_turn_summary:
                try:
                    self._on_turn_summary(m)
                except Exception:
                    pass

    @property
    def active_turn_id(self) -> int:
        with self._wake:
            return self._turn_id

    @property
    def is_playing(self) -> bool:
        with self._wake:
            return self._speaking or self._buf.buffered_bytes > 0

    @property
    def reported_latency_s(self) -> float:
        return self._reported_latency_ms / 1000.0

    @property
    def replay(self) -> RamReplayCapture:
        return self._replay

    def begin_turn(self, turn_id: Optional[int] = None) -> int:
        with self._wake:
            if self._metrics is not None and self._metrics.turn_id != turn_id:
                self._finish_metrics()
            if turn_id is None:
                self._turn_id += 1
                tid = self._turn_id
            else:
                tid = int(turn_id)
                self._turn_id = tid
            self._cancelled_turns.discard(tid)
            self._metrics = self._new_metrics(tid)
            self._primed = (self.prime_ms <= 0.0)
            self._prime_wait_since = None
            if self._resampler is not None:
                self._resampler.reset()
            self._wake.notify_all()
            return tid

    def push_pcm(self, data: bytes, turn_id: Optional[int] = None) -> bool:
        """Queue raw PCM bytes for the given turn. Returns False if stale/cancelled or overflowed."""
        if not data:
            return False
        with self._wake:
            tid = self._turn_id if turn_id is None else int(turn_id)
            if tid in self._cancelled_turns or tid < self._turn_id:
                if self._metrics is not None:
                    self._metrics.dropped_stale_bytes += len(data)
                return False
            if self._metrics is None or self._metrics.turn_id != tid:
                self._finish_metrics()
                self._turn_id = tid
                self._metrics = self._new_metrics(tid)
                self._primed = (self.prime_ms <= 0.0)
                self._prime_wait_since = None
            if self._replay.armed:
                self._replay.feed(data)
            self._metrics.note_arrival(len(data))
            self._metrics.note_pcm_stats(data)
            aligned, overflowed = self._buf.push(data)
            if overflowed:
                if self._on_error:
                    self._on_error("Output buffer overflow budget reached — cancelling turn.")
                self._cancelled_turns.add(tid)
                self._buf.clear()
                self._pending_fade = True
                return False
            if self._prime_wait_since is None and aligned > 0:
                self._prime_wait_since = time.monotonic()
            self._wake.notify_all()
            return True

    def mark_turn_end(self, turn_id: Optional[int] = None) -> None:
        with self._wake:
            tid = self._turn_id if turn_id is None else int(turn_id)
            if tid != self._turn_id:
                return
            self._buf.mark_turn_end()
            if self._replay.armed:
                self._replay.finish()
            self._wake.notify_all()

    def cancel_turn(self, turn_id: Optional[int] = None, *, server_initiated: bool = False) -> int:
        """
        Cancel active playback ONLY if a turn is active or audio is buffered.
        Idle cancel is a safe no-op that never discards a future turn.
        """
        with self._wake:
            has_active = self._speaking or self._buf.buffered_bytes > 0 or (
                self._metrics is not None and not self._buf.turn_ended and self._metrics.chunks_received > 0
            )
            if not has_active and turn_id is None:
                return 0
            tid = self._turn_id if turn_id is None else int(turn_id)
            self._cancelled_turns.add(tid)
            # Keep set bounded
            if len(self._cancelled_turns) > 64:
                oldest = sorted(self._cancelled_turns)[:32]
                for old_id in oldest:
                    self._cancelled_turns.discard(old_id)
            dropped = self._buf.clear()
            if self._metrics is not None and self._metrics.turn_id == tid:
                if server_initiated:
                    self._metrics.server_interrupts += 1
                else:
                    self._metrics.local_interrupts += 1
                self._metrics.dropped_stale_bytes += dropped
                self._finish_metrics()
            self._pending_fade = True
            self._primed = False
            self._prime_wait_since = None
            self._starve_since = None
            self._play_cursor = 0.0
            if self._resampler is not None:
                self._resampler.reset()
            self._replay.clear()
            self._set_speaking(False)
            self._wake.notify_all()
            return dropped

    def last_summaries(self, limit: int = 5) -> list[dict]:
        with self._wake:
            return list(self._history)[-max(1, limit):]

    def _run(self) -> None:
        # Raise Windows writer thread priority so GIL/UI bursts don't stall speaker writes (no admin needed).
        try:
            import os as _os
            if _os.name == "nt":
                import ctypes
                k32 = ctypes.windll.kernel32
                k32.SetThreadPriority(k32.GetCurrentThread(), 2)  # THREAD_PRIORITY_HIGHEST
        except Exception:
            pass
        chunk_bytes_in = (self.write_frames * self.input_rate // self.output_rate) * SAMPLE_WIDTH
        chunk_bytes_in = max(SAMPLE_WIDTH * 64, chunk_bytes_in & ~1)
        rebuffer_bytes = int(self.input_rate * SAMPLE_WIDTH * (self.rebuffer_ms / 1000.0)) & ~1

        while not self._stop.is_set():
            prime_bytes = int(self.input_rate * SAMPLE_WIDTH * (self._effective_prime_ms / 1000.0)) & ~1
            wait_t0 = time.monotonic()
            with self._wake:
                if self._buf.buffered_bytes == 0:
                    if self._buf.turn_ended and self._speaking:
                        # Clean end of turn: flush resampler, finalize metrics, drop speaking flag
                        if self._resampler is not None:
                            self._resampler.flush()
                        self._finish_metrics()
                        self._primed = False
                        self._prime_wait_since = None
                        self._starve_since = None
                        self._buf.clear()
                        self._set_speaking(False)
                    self._wake.wait(timeout=0.05)
                    continue

                # Priming / adaptive jitter cushion gate before starting a turn
                if not self._primed:
                    avail = self._buf.buffered_bytes
                    waited_ms = (
                        (time.monotonic() - self._prime_wait_since) * 1000.0
                        if self._prime_wait_since is not None
                        else 0.0
                    )
                    if (
                        avail >= prime_bytes
                        or self._buf.turn_ended
                        or waited_ms >= self.prime_timeout_ms
                    ):
                        self._primed = True
                        self._starve_since = None
                    else:
                        remain = max(0.005, (self.prime_timeout_ms - waited_ms) / 1000.0)
                        self._wake.wait(timeout=min(0.02, remain))
                        continue

                flush = self._buf.turn_ended
                raw_in = self._buf.pop(chunk_bytes_in, flush_partial=flush)
                if not raw_in:
                    # Hysteresis: tolerate short packet jitter (< starve_hysteresis_ms) without
                    # slamming back into a full hard rebuffer pause/click mid-sentence.
                    if self._speaking and not self._buf.turn_ended and rebuffer_bytes > 0:
                        now_m = time.monotonic()
                        if self._starve_since is None:
                            self._starve_since = now_m
                        elif (now_m - self._starve_since) * 1000.0 >= self.starve_hysteresis_ms:
                            self._primed = False
                            self._prime_wait_since = now_m
                            self._starve_since = None
                            if self._metrics is not None:
                                self._metrics.rebuffer_count += 1
                    self._wake.wait(timeout=0.015)
                    continue
                self._starve_since = None

                tid = self._turn_id
                buf_ms = self._buf.buffered_ms
                metrics = self._metrics
                do_fade = self._pending_fade
                self._pending_fade = False

            wait_ms = (time.monotonic() - wait_t0) * 1000.0
            if do_fade:
                raw_in = _fade_in_head_int16(raw_in, fade_ms=3.0, sample_rate=self.input_rate)

            if not self._ensure_stream():
                if metrics is not None:
                    metrics.write_errors += 1
                time.sleep(0.05)
                continue

            self._set_speaking(True)

            out_bytes = self._resampler.process(raw_in) if self._resampler is not None else raw_in
            if not out_bytes:
                continue

            now_wall = time.time()
            dur_s = len(raw_in) / max(1, self.input_rate * SAMPLE_WIDTH)
            first_sound = self.write_frames / max(1, self.output_rate)
            horizon = max(0.25, self.reported_latency_s + 0.15)
            if not (now_wall <= self._play_cursor <= now_wall + horizon):
                self._play_cursor = now_wall + first_sound
            at_wall = self._play_cursor
            self._play_cursor += dur_s

            # Dispatch visual/echo BEFORE blocking write returns? No: enqueue non-blocking
            # so visual processing runs in its own thread and never delays speaker writes.
            if self._on_played_batch is not None:
                try:
                    self._on_played_batch(raw_in, at_wall, tid, self.input_rate)
                except Exception:
                    pass

            wr_t0 = time.monotonic()
            underflow = False
            try:
                res = self._stream.write(out_bytes)
                underflow = bool(res)
            except Exception as e:
                if metrics is not None:
                    metrics.write_errors += 1
                if self._on_error:
                    self._on_error(f"Output write failed: {e}")
                self._close_stream()
                continue
            wr_ms = (time.monotonic() - wr_t0) * 1000.0

            if metrics is not None:
                metrics.note_write(len(raw_in), buf_ms, wait_ms, wr_ms, underflow)
