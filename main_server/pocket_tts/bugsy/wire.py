"""Binary framing for the private Pocket TTS stream."""

import json
import struct

RECORD = struct.Struct("!cI")


def record(kind, payload):
    return RECORD.pack(kind, len(payload)) + payload


def json_record(kind, payload):
    return record(kind, json.dumps(payload, separators=(",", ":")).encode())


def percentiles(samples):
    if not samples:
        return {}
    values = sorted(samples)
    return {f"p{p}": round(values[max(0, (len(values) * p + 99) // 100 - 1)], 2) for p in (50, 95, 99)}
