"""Exact-key context snapshots with a static Ribbon retrieval index."""

from __future__ import annotations

import mmap
import os
import tempfile
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from struct import Struct

from .business import require
from .harness import atomic

MAGIC = b"RIBBON01"
HEADER = Struct("<8sIII")  # magic, record count, columns, seed
WORD = Struct("<I")
ENTRY = Struct("<QHI")  # absolute payload position, key bytes, value bytes
WIDTH = 64
BAND = Struct(f"<{WIDTH}I")
MAX_RECORDS = 100_000
MAX_BYTES = 64 * 1024**2
KEY = {"type": "string", "minLength": 1, "maxLength": 256}
PACK = {
    "name": "context-vault-o1",
    "description": (
        "Recover exact keyed context across compaction with a deterministic "
        "Ribbon index, pinned SHA-256 and read-only mmap. Missing keys return null."
    ),
    "errors": ["compaction rot", "context bloat", "KV cache thrash", "stale context"],
    "inputSchema": {
        "type": "object",
        "properties": {
            "records": {
                "type": "object",
                "minProperties": 1,
                "maxProperties": MAX_RECORDS,
                "propertyNames": KEY,
                "additionalProperties": {"type": "string", "maxLength": 262144},
            },
            "keys": {
                "type": "array",
                "items": KEY,
                "minItems": 1,
                "maxItems": 4096,
                "uniqueItems": True,
            },
        },
        "required": ["records", "keys"],
        "additionalProperties": False,
    },
}


def _key(key):
    require(type(key) is str and 0 < len(key) <= 256, "invalid context key")
    return key.encode()


def _row(key, slots, seed):
    # A narrow band of coefficients starting at a uniformly chosen column.
    raw = sha256(WORD.pack(seed) + key).digest()
    column = int.from_bytes(raw[:8], "little") % (slots - WIDTH + 1)
    return column, int.from_bytes(raw[8:16], "little") | 1


def _xor(words, column, mask):
    value = 0
    while mask:
        bit = mask & -mask
        value ^= words[column + bit.bit_length() - 1]
        mask ^= bit
    return value


def _solve(keys, slots, seed):
    """Banded Gaussian elimination over GF(2), with a 32-bit right hand side."""
    rows = [None] * slots
    for ordinal, key in enumerate(keys):
        column, mask = _row(key, slots, seed)
        while rows[column] is not None:
            other, rhs = rows[column]
            mask ^= other
            ordinal ^= rhs
            if not mask:
                return None  # dependent row, retry the whole build deterministically
            advance = (mask & -mask).bit_length() - 1
            column += advance
            mask >>= advance
        rows[column] = (mask, ordinal)

    words = [0] * slots
    for column in reversed(range(slots)):
        if rows[column] is not None:
            mask, rhs = rows[column]
            words[column] = rhs ^ _xor(words, column, mask ^ 1)
    return words


def build(path, records):
    """Replace the snapshot atomically. Keep the returned digest independently."""
    require(type(records) is dict and 0 < len(records) <= MAX_RECORDS, "invalid records")
    pairs = []
    size = 0
    for key, value in records.items():
        key = _key(key)
        require(type(value) is str and len(value) <= 262144, "invalid context")
        value = value.encode()
        size += len(key) + len(value)
        require(size <= MAX_BYTES, "context snapshot too large")
        pairs.append((key, value))
    pairs.sort()
    slots = WIDTH + (5 * len(pairs) + 3) // 4
    for seed in range(32):
        words = _solve((key for key, _ in pairs), slots, seed)
        if words is not None:
            break
    else:
        raise ValueError("cannot construct a full rank Ribbon index")
    image = bytearray(HEADER.pack(MAGIC, len(pairs), slots, seed))
    for word in words:
        image.extend(WORD.pack(word))
    offset = len(image) + len(pairs) * ENTRY.size
    for key, value in pairs:
        image.extend(ENTRY.pack(offset, len(key), len(value)))
        offset += len(key) + len(value)
    for key, value in pairs:
        image.extend(key)
        image.extend(value)
    atomic(path, image)
    return {
        "sha256": sha256(image).hexdigest(),
        "records": len(pairs),
        "bytes": len(image),
        "ribbon_bytes": slots * WORD.size,
    }


def _stamp(file):
    stat = os.fstat(file.fileno())
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


class Vault:
    """Verify once on open. Never follow a replacement to an unpinned revision."""

    def __init__(self, path, pin):
        with ExitStack() as stack:
            self.file = stack.enter_context(Path(path).open("rb"))
            self.stamp = _stamp(self.file)
            self.image = stack.enter_context(
                mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
            )
            require(sha256(self.image).hexdigest() == pin, "context digest mismatch")
            require(len(self.image) >= HEADER.size, "missing context header")
            magic, self.count, self.slots, self.seed = HEADER.unpack_from(self.image)
            self.directory = HEADER.size + self.slots * WORD.size
            self.data = self.directory + self.count * ENTRY.size
            require(
                magic == MAGIC
                and self.count > 0
                and self.slots >= WIDTH
                and self.data <= len(self.image),
                "invalid context index",
            )
            self._stack = stack.pop_all()

    def close(self):
        self._stack.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def lookup(self, key):
        key = _key(key)
        require(_stamp(self.file) == self.stamp, "context changed while mapped")
        column, mask = _row(key, self.slots, self.seed)
        # Only one contiguous band is touched, independent of the record count.
        band = BAND.unpack_from(self.image, HEADER.size + column * WORD.size)
        ordinal = _xor(band, 0, mask)
        value = None
        if ordinal < self.count:
            start, n, m = ENTRY.unpack_from(self.image, self.directory + ordinal * ENTRY.size)
            require(
                self.data <= start and start + n + m <= len(self.image), "invalid context entry"
            )
            # A Ribbon retrieval structure supplies no membership guarantee.
            # Always compare the original bytes, even for singleton maps.
            if self.image[start : start + n] == key:
                value = self.image[start + n : start + n + m].decode()
        require(_stamp(self.file) == self.stamp, "context changed while mapped")
        return value


def run(payload: dict) -> dict:
    require(
        type(payload) is dict and set(payload) == {"records", "keys"}, "supply records and keys"
    )
    keys = payload["keys"]
    require(type(keys) is list and 1 <= len(keys) <= 4096, "invalid query count")
    for key in keys:
        _key(key)
    require(len(set(keys)) == len(keys), "duplicate query")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "snapshot"
        manifest = build(path, payload["records"])
        with Vault(path, manifest["sha256"]) as snapshot:
            return {"manifest": manifest, "values": {k: snapshot.lookup(k) for k in keys}}


def benchmark() -> dict:
    """Compare against keeping just the latest 64 entries after compaction."""
    records = {f"task-{i}": f"pinned observation {i}" for i in range(1024)}
    keys = list(records)[::16]
    window = dict(list(records.items())[-64:])
    result = run({"records": records, "keys": keys})
    return dict(
        metric="exact context hits",
        cases=len(keys),
        baseline=sum(window.get(k) == records[k] for k in keys),
        candidate=sum(result["values"][k] == records[k] for k in keys),
        **result["manifest"],
    )
