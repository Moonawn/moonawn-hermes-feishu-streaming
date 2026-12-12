"""Bounded, process-local timing correlation. Never persist message or user IDs."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
import math
import threading
import time

_current = ContextVar('moonawn_run_timing', default=None)
STAGES = frozenset({'stop_dispatch', 'stop_observed', 'final_delivery', 'store_read',
                    'store_write', 'sdk_queue', 'sdk_request', 'sdk_roundtrip',
                    'card_render', 'health_write', 'inbound_decode', 'chat_lookup',
                    'sender_lookup', 'quote_lookup', 'processing_start', 'processing_complete',
                    'before_finalize', 'api_create', 'api_send', 'api_update',
                    'api_readback', 'api_seal', 'writer_lock'})
MARKS = frozenset({'received', 'loop_enter', 'normalized', 'guard_enter', 'native_dispatch',
                   'background_start', 'consumer_start', 'first_model_event',
                   'first_content', 'first_tool', 'first_card_ack', 'host_final',
                   'commit_start', 'final_card_ack', 'confirmed', 'sealed', 'cancelled', 'background_end'})


@contextmanager
def trace_scope(trace):
    token = _current.set(trace)
    try:
        yield trace
    finally:
        _current.reset(token)


def current_trace():
    return _current.get()


class RunTrace:
    def __init__(self, number, *, clock=time.monotonic):
        self.number, self.clock = number, clock
        self.started = clock()
        self.marks, self.stages = {}, {}
        self._lock = threading.Lock()

    def mark(self, name):
        if name not in MARKS:
            raise ValueError('unknown timing boundary')
        elapsed = max(0, round((self.clock() - self.started) * 1000, 3))
        with self._lock:
            self.marks.setdefault(name, elapsed)

    def record(self, stage, seconds):
        if stage not in STAGES:
            raise ValueError('unknown diagnostic stage')
        if not math.isfinite(seconds) or seconds < 0:
            return
        ms = round(seconds * 1000, 3)
        with self._lock:
            row = self.stages.setdefault(stage, {'count': 0, 'total_ms': 0, 'max_ms': 0})
            row['count'] += 1
            row['total_ms'] = round(row['total_ms'] + ms, 3)
            row['max_ms'] = max(row['max_ms'], ms)

    def snapshot(self):
        with self._lock:
            return {'run': self.number, 'marks_ms': dict(self.marks),
                    'stages': {k: dict(v) for k, v in self.stages.items()}}


class TraceBook:
    def __init__(self, *, limit=64, clock=time.monotonic):
        self.limit, self.clock = limit, clock
        self._lock = threading.Lock()
        self._runs, self._aliases = OrderedDict(), OrderedDict()
        self._number = 0

    def begin(self, private_key):
        if not private_key:
            return None
        with self._lock:
            run = self._runs.get(private_key)
            if run is None:
                self._number += 1
                run = self._runs[private_key] = RunTrace(self._number, clock=self.clock)
                while len(self._runs) > self.limit:
                    self._runs.popitem(last=False)
            return run

    def associate(self, private_key, run):
        if not private_key or run is None:
            return
        with self._lock:
            self._aliases[private_key] = run
            self._aliases.move_to_end(private_key)
            while len(self._aliases) > self.limit:
                self._aliases.popitem(last=False)

    def find(self, private_key):
        with self._lock:
            return self._aliases.get(private_key) or self._runs.get(private_key)

    def snapshot(self):
        with self._lock:
            runs = list(self._runs.values())
        return [run.snapshot() for run in runs]
