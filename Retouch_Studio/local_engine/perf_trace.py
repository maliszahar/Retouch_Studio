"""Retouch Studio 2.0.31: numeric-only workflow timings; never photo/path/token payloads."""
from contextlib import contextmanager
import json
import math
import time

FIELDS = {"width", "height", "bytes", "count", "input_side", "cpu", "cache_hit", "failed"}


def clean_event(event):
    if not isinstance(event, dict):
        return None
    stage = event.get("stage")
    if not isinstance(stage, str) or not stage or len(stage) > 80 or not all(c.isalnum() or c in "_." for c in stage):
        return None
    ms = event.get("ms")
    if type(ms) not in (float, int) or not math.isfinite(ms) or ms < 0:
        return None
    value = {"stage": stage, "ms": round(ms, 3)}
    for key in FIELDS:
        item = event.get(key)
        if type(item) in (int, float, bool) and math.isfinite(item):
            value[key] = item
    return value


def emit(stage, ms, **fields):
    value = clean_event({"stage": stage, "ms": ms, **fields})
    if value:
        print("RS_WORKFLOW_TIMING:" + json.dumps(value), flush=True)


@contextmanager
def span(stage, **fields):
    began = time.perf_counter()
    failed = False
    try:
        yield
    except BaseException:
        failed = True
        raise
    finally:
        emit(stage, (time.perf_counter() - began) * 1000, failed=failed, **fields)
