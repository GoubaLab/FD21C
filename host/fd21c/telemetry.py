"""Opt-in bounded request logs. Logging failures never change USB semantics.

These are host-observed requests/transfers, not passive USB token captures.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import threading
import time
import uuid

log = logging.getLogger(__name__)
DEFAULT_MAX_BYTES = 16 * 1024 * 1024
MIN_MAX_BYTES = 1024
MAX_MAX_BYTES = 1024 * 1024 * 1024
RESERVED_BYTES = 512
MAX_RECORD_BYTES = 32768
_RESERVED = {'schema', 'session', 'seq', 'time_utc', 'time_monotonic', 'event'}


def validate_max_bytes(value):
    if isinstance(value, bool) or not isinstance(value, int) or not MIN_MAX_BYTES <= value <= MAX_MAX_BYTES:
        raise ValueError(f'log size must be an integer between {MIN_MAX_BYTES} and {MAX_MAX_BYTES} bytes')
    return value


def _safe(value, depth=0, budget=None):
    """Bound memory/record growth and never call arbitrary object repr methods."""
    if budget is None:
        budget = [256]
    if budget[0] <= 0:
        return '<maximum log fields>'
    budget[0] -= 1
    if value is None or isinstance(value, (bool, int)):
        # Huge integers can exceed JSON's conversion limit and record budget.
        return value if not isinstance(value, int) or value.bit_length() <= 256 else '<integer too large>'
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return value[:4096] + ('...[truncated]' if len(value) > 4096 else '')
    if isinstance(value, (bytes, bytearray, memoryview)):
        if isinstance(value, memoryview):
            length = value.nbytes
            # Slice elements before copying even for non-contiguous/wide views.
            data = value[:max(1, 256 // value.itemsize)].tobytes()[:256]
        else:
            length = len(value)
            data = bytes(value[:256])
        return {'hex': data.hex(), 'length': length, 'truncated': length > len(data)}
    if depth >= 4:
        return '<maximum log depth>'
    if isinstance(value, dict):
        result = {}
        for index, (key, item) in enumerate(value.items()):
            if index == 64:
                result['_fields_truncated'] = True
                break
            if isinstance(key, str):
                result[key[:128]] = _safe(item, depth + 1, budget)
            if budget[0] <= 0:
                result['_fields_truncated'] = True
                break
        return result
    if isinstance(value, (list, tuple)):
        result = []
        for item in value[:64]:
            result.append(_safe(item, depth + 1, budget))
            if budget[0] <= 0:
                break
        if len(value) > len(result):
            result.append('<items truncated>')
        return result
    return {'unsupported_log_type': type(value).__name__}


class NullTrace:
    """No-op sink; ``status.reason == 'not_requested'`` distinguishes disabled logs."""
    def emit(self, event, /, **fields):
        return False

    def close(self):
        pass

    @property
    def status(self):
        return {'enabled': False, 'reason': 'not_requested', 'bytes_written': 0,
                'records_written': 0, 'complete': False}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class JsonlTrace:
    """Exclusive new file, ordered bounded records, explicit incomplete status.

    Failure to open is reported to the caller before device interaction. Once
    started, size limits/write errors stop logging and issue one warning while
    the caller's USB session continues. The in-memory status remains readable.
    """
    def __init__(self, path, *, max_bytes=DEFAULT_MAX_BYTES):
        self.max_bytes = validate_max_bytes(max_bytes)
        self.path = Path(path)
        self.session = str(uuid.uuid4())
        self._sequence = 0
        self._bytes = 0
        self._closed = False
        self._enabled = True
        self._reason = 'active'
        self._error = None
        self._lock = threading.RLock()
        self._stream = self.path.open('x', encoding='utf-8', newline='\n')
        self.emit('session_start', scope='host-observed USB requests/transfers; not raw bus packets')

    @property
    def status(self):
        """Snapshot only; ``complete`` means a clean close without storage/size loss.

        Payload truncation is separately marked in each record. ``enabled`` is
        false after any stop/close; ``reason`` and ``error`` remain available to
        CLI/GUI callers even when a storage failure prevents a terminal record.
        """
        with self._lock:
            return {'enabled': self._enabled and not self._closed, 'reason': self._reason,
                    'bytes_written': self._bytes, 'records_written': self._sequence,
                    'complete': self._closed and self._reason == 'closed',
                    'error': self._error, 'session': self.session}

    def _record(self, event, fields):
        record = {key: value for key, value in _safe(fields).items() if key not in _RESERVED}
        record.update(schema='fd21c-request-log-v1', session=self.session,
                      seq=self._sequence + 1, time_utc=datetime.now(timezone.utc).isoformat(),
                      time_monotonic=time.monotonic(), event=str(event)[:128])
        encoded = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n'
        if len(encoded.encode('utf-8')) > MAX_RECORD_BYTES:
            record = {key: value for key, value in record.items() if key in _RESERVED}
            record['fields_truncated'] = True
            record['reason'] = 'record_size_limit'
            encoded = json.dumps(record, separators=(',', ':')) + '\n'
        return encoded

    def _write(self, encoded):
        written = self._stream.write(encoded)
        if written != len(encoded):
            raise OSError('Short request-log write')
        self._stream.flush()
        self._bytes += len(encoded.encode('utf-8'))
        self._sequence += 1

    def _stop(self, reason, error=None):
        self._enabled = False
        self._reason = reason
        self._error = error
        try:
            log.warning('Request log stopped (%s): %s; USB operation continues, log is incomplete%s',
                        reason, self.path, f': {error}' if error else '')
        except Exception:
            # A user-installed logging handler must not break device callbacks.
            pass

    def emit(self, event, /, **fields):
        with self._lock:
            if not self._enabled or self._closed:
                return False
            try:
                encoded = self._record(event, fields)
                if self._bytes + len(encoded.encode('utf-8')) > self.max_bytes - RESERVED_BYTES:
                    terminal = self._record('trace_truncated', {'reason': 'file_size_limit',
                                                              'max_bytes': self.max_bytes})
                    if self._bytes + len(terminal.encode('utf-8')) <= self.max_bytes:
                        self._write(terminal)
                    self._stop('file_size_limit')
                    return False
                self._write(encoded)
                return True
            except Exception as exc:
                self._stop('write_error', f'{type(exc).__name__}: {str(exc)[:256]}')
                return False

    def close(self):
        with self._lock:
            if self._closed:
                return
            if self._enabled:
                self.emit('session_end')
            self._closed = True
            try:
                self._stream.close()
            except Exception as exc:
                self._stop('close_error', f'{type(exc).__name__}: {str(exc)[:256]}')
            if self._enabled:
                self._enabled = False
                self._reason = 'closed'

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


_null_trace = NullTrace()
_current_trace = ContextVar('fd21c_request_trace', default=_null_trace)


def active_trace():
    return _current_trace.get()


@contextmanager
def trace_session(trace):
    """Bind a sink to this context; ownership/close belongs to the caller."""
    token = _current_trace.set(trace)
    try:
        yield trace
    finally:
        _current_trace.reset(token)
