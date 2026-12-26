"""Persistent two-tier dispatch over a fixed roster of recurring jobs."""

from __future__ import annotations

from struct import Struct
from zlib import crc32

from .business import require

HEADER = Struct("<4sQHHQ")  # format, seed, priority size, tail size, dispatch number
WORD = Struct("<I")
COUNTER = Struct("<Q")
MAX_JOBS = 2328
STATE_BYTES = HEADER.size + WORD.size * (MAX_JOBS + 1)  # last word is CRC32
PERIOD = 20
MAX_SEED = 2**53 - 1
ROSTER = {
    "type": "array",
    "maxItems": MAX_JOBS,
    "uniqueItems": True,
    "items": {"type": "integer", "minimum": 0, "maximum": 2**32 - 1},
}
PACK = {
    "name": "softwarp-scheduler",
    "description": (
        "Feistel-shuffle recurring jobs within two priority tiers. Keep unique "
        "IDs across both tiers, up to 2328 total. A backlogged tail receives "
        "at least one dispatch in every 20. Packed state is 9340 bytes."
    ),
    "errors": ["starving queues", "tail starvation", "priority inversion"],
    "inputSchema": {
        "type": "object",
        "properties": {
            "priority": ROSTER,
            "tail": ROSTER,
            "seed": {"type": "integer", "minimum": 0, "maximum": MAX_SEED, "default": 0},
            "steps": {"type": "integer", "minimum": 1, "maximum": 16384},
        },
        "required": ["priority", "tail", "steps"],
        "additionalProperties": False,
    },
}


def _permute(index, size, seed):
    """Cycle walk a balanced Feistel permutation back into [0, size)."""
    if size == 1:
        return 0
    bits = ((size - 1).bit_length() + 1) // 2
    mask = (1 << bits) - 1
    while True:
        left, right = index >> bits, index & mask
        for r in range(6):
            # Integer mixing for dispersion only. Dispatch order is public.
            x = (seed ^ (r * 0x9E3779B9) ^ right) & 0xFFFFFFFFFFFFFFFF
            x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
            x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
            left, right = right, left ^ ((x ^ (x >> 31)) & mask)
        index = (left << bits) | right
        if index < size:
            return index


def _validate(priority, tail, seed):
    require(
        type(priority) is list
        and type(tail) is list
        and 1 <= len(priority) + len(tail) <= MAX_JOBS,
        "invalid roster size",
    )
    ids = priority + tail
    require(
        all(type(i) is int and 0 <= i < 2**32 for i in ids) and len(set(ids)) == len(ids),
        "unique unsigned 32-bit jobs required",
    )
    require(type(seed) is int and 0 <= seed <= MAX_SEED, "invalid shuffle seed")


class Scheduler:
    """All persistent state fits in one fixed-size buffer, including the roster."""

    __slots__ = ("_state",)

    def __init__(self, priority, tail, seed=0):
        _validate(priority, tail, seed)
        self._state = bytearray(STATE_BYTES)
        HEADER.pack_into(self._state, 0, b"SWP1", seed, len(priority), len(tail), 0)
        for i, job in enumerate(priority + tail):
            WORD.pack_into(self._state, HEADER.size + WORD.size * i, job)

    def snapshot(self):
        checksum = crc32(memoryview(self._state)[: -WORD.size])
        WORD.pack_into(self._state, -WORD.size, checksum)
        return bytes(self._state)

    @classmethod
    def resume(cls, snapshot):
        require(
            isinstance(snapshot, bytes)
            and len(snapshot) == STATE_BYTES
            and WORD.unpack_from(snapshot, -WORD.size)[0] == crc32(snapshot[: -WORD.size]),
            "corrupted scheduler state",
        )
        magic, seed, high, low, count = HEADER.unpack_from(snapshot)
        require(magic == b"SWP1" and high + low <= MAX_JOBS, "invalid scheduler header")
        jobs = [
            WORD.unpack_from(snapshot, HEADER.size + WORD.size * i)[0] for i in range(high + low)
        ]
        restored = cls(jobs[:high], jobs[high:], seed)
        COUNTER.pack_into(restored._state, HEADER.size - COUNTER.size, count)
        return restored

    def dispatch(self):
        _, seed, high, low, count = HEADER.unpack_from(self._state)
        require(count < 2**64 - 1, "dispatch counter exhausted")
        is_tail = bool(low and (not high or count % PERIOD == 0))
        # Number of previous visits to this lane, including partial periods.
        served = (count + PERIOD - 1) // PERIOD if high and low else 0
        visits = (served if is_tail else count - served) if high and low else count
        start, size = (high, low) if is_tail else (0, high)
        epoch, rank = divmod(visits, size)
        salt = seed ^ (epoch * 0x9E3779B97F4A7C15) ^ (int(is_tail) << 63)
        slot = start + _permute(rank, size, salt)
        job = WORD.unpack_from(self._state, HEADER.size + slot * WORD.size)[0]
        COUNTER.pack_into(self._state, HEADER.size - COUNTER.size, count + 1)
        return job, is_tail


def run(payload: dict) -> dict:
    require(
        type(payload) is dict
        and {"priority", "tail", "steps"} <= set(payload) <= {"priority", "tail", "steps", "seed"},
        "invalid scheduler input",
    )
    steps = payload["steps"]
    require(type(steps) is int and 1 <= steps <= 16384, "invalid dispatch count")
    scheduler = Scheduler(payload["priority"], payload["tail"], payload.get("seed", 0))
    jobs, served = [], 0
    for _ in range(steps):
        job, is_tail = scheduler.dispatch()
        jobs.append(job)
        served += is_tail
    return {"jobs": jobs, "tail_served": served, "state_bytes": len(scheduler.snapshot())}


def benchmark() -> dict:
    """Distinct tail jobs dispatched vs strict priority with continuous backlog."""
    priority, tail, steps = list(range(128)), list(range(128, 178)), 1000
    strict = [priority[i % len(priority)] for i in range(steps)]
    result = run({"priority": priority, "tail": tail, "steps": steps})
    return {
        "metric": "distinct tail jobs in 1000 dispatches",
        "cases": len(tail),
        "baseline": len(set(strict).intersection(tail)),
        "candidate": len(set(result["jobs"]).intersection(tail)),
        "state_bytes": result["state_bytes"],
        "tail_served": result["tail_served"],
    }
