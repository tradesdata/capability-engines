"""Exact evidence, goal-conditioned topic selection and sparse corpus search.

A returned passage is a lead. Relevance, independent review and a measured
business effect are three separate events.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import heapq
import math
import re

STOP = frozenset(
    """a about above after again against ago ai all also am an and any are around as at
be because been before being below both but by can could day did do does doing done each ever
every few first for from further get got had has have having he her here hers him his how i if in
into is it its just know last like look made make many me more most much my need new no now of off
on once one only or other our out over own post really same see she should so some such take than
that the their them then there these they thing this those through time to too two under up use used
using very was way we well were what when where which while who why will with would you your
people today thread want work works world thing going better best build built right years
com tco github http https www""".split()
)
TOKEN = re.compile(r"(?u)\b[^\W\d_][\w-]{1,35}\b")
LINK = re.compile(r"https?://\S+|[@#]\w+")


def terms(text):
    for word in TOKEN.findall(LINK.sub(" ", text).casefold()):
        if word not in STOP:
            yield (
                word[:-1]
                if len(word) > 4
                and word.endswith("s")
                and not word.endswith(("ss", "us", "is"))
                else word
            )


def hash_text(text):
    return sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Document:
    key: str
    text: str
    locator: str = ""

    def passage(self, start=0, end=None):
        body = self.text[start:end]
        if start < 0 or not body.strip():
            raise ValueError("empty witness")
        return {
            "id": self.key,
            "locator": self.locator,
            "start": start,
            "end": start + len(body),
            "text": body,
            "sha256": hash_text(body),
            "source_sha256": hash_text(self.text),
        }

    def verify(self, span):
        try:
            return self.passage(span["start"], span["end"]) == span
        except (KeyError, TypeError, ValueError):
            return False


def select_passage(doc, query, size=460):
    """Keep original character offsets even for Unicode, code and repeated paragraphs."""
    if len(doc.text) <= size:
        return doc.passage()
    if size < 60:
        raise ValueError("passage budget too small")
    focus = Counter(terms(query))
    best = (-math.inf, 0, 0)
    for i in range(0, len(doc.text), max(1, size // 2)):
        start = max(0, min(i, len(doc.text) - size))
        boundary = max(
            doc.text.rfind("\n", start, start + size // 5),
            doc.text.rfind(". ", start, start + size // 5),
        )
        if start and boundary >= start:
            start = boundary + 1
        while start < len(doc.text) and doc.text[start].isspace():
            start += 1
        end = min(start + size, len(doc.text))
        if start >= end:
            continue
        snippet = doc.text[start:end]
        vocab = set(terms(snippet))
        score = sum(math.log1p(focus[t]) for t in sorted(vocab & focus.keys()))
        score += 0.025 * min(len(vocab), 35) - 0.4 * len(LINK.findall(snippet))
        best = max(best, (score, -start, end))
    return doc.passage(-best[1], best[2])


class Topics:
    """Inverted cosine index with deterministic bounded, cohesive topic groups."""

    def __init__(self, documents):
        self.docs = {d.key: d for d in documents}
        counts = {k: Counter(terms(d.text)) for k, d in self.docs.items()}
        df = Counter(t for c in counts.values() for t in c)
        self.idf = {t: math.log((len(counts) + 1) / (1 + n)) + 1 for t, n in df.items()}
        self.vectors = {i: self.vector(c) for i, c in counts.items()}
        self.index = defaultdict(list)
        for key, vector in self.vectors.items():
            for word, weight in vector.items():
                self.index[word].append((key, weight))

    def vector(self, counts):
        weighted = {
            t: (1 + math.log(n)) * self.idf[t]
            for t, n in counts.items()
            if t in self.idf
        }
        norm = math.sqrt(sum(x * x for x in weighted.values())) or 1.0
        return {t: w / norm for t, w in weighted.items()}

    def scores(self, vector):
        scores = Counter()
        for term, weight in vector.items():
            for key, w in self.index.get(term, ()):
                scores[key] += w * weight
        return scores

    def search(self, goal, limit=6):
        scores = self.scores(self.vector(Counter(terms(goal))))
        return [(self.docs[k], s) for k, s in scores.most_common(limit) if s > 0]

    def groups(self, goals, width=6, min_similarity=0.09):
        if not goals or width < 1 or not 0 < min_similarity <= 1:
            raise ValueError(
                "positive width, a similarity threshold and named goals required"
            )
        weights = {
            k: self.scores(self.vector(Counter(terms(g)))) for k, g in goals.items()
        }
        routes = {
            i: max(
                [(s[i], goal) for goal, s in weights.items()] + [(1e-12, "unassigned")]
            )
            for i in self.docs
        }
        available = set(self.docs)
        for seed in sorted(available, key=lambda k: (-routes[k][0], k)):
            if seed not in available:
                continue
            available.remove(seed)
            score, goal = routes[seed]
            neighbors = self.scores(self.vectors[seed])
            nearby = heapq.nsmallest(
                width - 1,
                (
                    i
                    for i, s in neighbors.items()
                    if i in available
                    and s >= min_similarity
                    and routes[i][1] in (goal, "unassigned")
                ),
                key=lambda i: (-neighbors[i], i),
            )
            available.difference_update(nearby)
            members = [seed, *nearby]
            centroid = Counter()
            for i in members:
                centroid.update(self.vectors[i])
            yield {
                "goal": goal,
                "members": members,
                "terms": [w for w, _ in centroid.most_common(10)],
                "similarities": [round(neighbors[k], 5) for k in members],
                "relevance": round(score, 5),
            }


def _questions(queries, limit, batch_size):
    if (
        type(limit) is not int
        or type(batch_size) is not int
        or limit < 1
        or batch_size < 1
        or not queries
    ):
        raise ValueError("nonempty queries and positive sizes required")
    q = [Counter(terms(s)) for s in queries]
    vocab = {word: i for i, word in enumerate(sorted(set().union(*q)))}
    return q, vocab


def _matrix(rows, vocab):
    from array import array
    import numpy as np
    from scipy.sparse import csr_matrix

    data, idx, offsets = array("f"), array("i"), array("i", [0])
    for counts in rows:
        for term, n in counts.items():
            idx.append(vocab[term])
            data.append(1 + math.log(n))
        offsets.append(len(idx))
    result = csr_matrix(
        (np.asarray(data), np.asarray(idx), np.asarray(offsets)),
        shape=(len(offsets) - 1, len(vocab)),
    )
    result.sort_indices()
    return result


def _score(q, vocab, total, df, blocks, limit, load):
    """Same query subspace, IDF and tie order for a live stream and a saved index."""
    import numpy as np

    idf = (1 + np.log((1 + total) / (1 + df))).astype(np.float32)

    def normalized(m):
        m = m.multiply(idf).tocsr()
        norm = np.sqrt(m.multiply(m).sum(axis=1)).A1
        return m.multiply((1 / np.maximum(norm, 1e-8))[:, None]).tocsr()

    qt = normalized(_matrix(q, vocab)).transpose()
    hits = [[] for _ in q]
    for start, mat in blocks:
        similarities = (normalized(mat) @ qt).tocsc()
        for j, heap in enumerate(hits):
            a, b = similarities.indptr[j : j + 2]
            values = similarities.data[a:b]
            indices = similarities.indices[a:b]
            if len(values) > limit:
                cut = np.partition(values, -limit)[-limit]
                above = np.flatnonzero(values > cut)
                tied = np.flatnonzero(values == cut)
                winners = np.concatenate(
                    (above, tied[np.argsort(-indices[tied])[: limit - len(above)]])
                )
            else:
                winners = range(len(values))
            for i in winners:
                # Later inputs won exact ties in the streaming reader. Bind
                # that order to the row, independent of partition boundaries.
                hit = (float(values[i]), start + int(indices[i]))
                if len(heap) < limit:
                    heapq.heappush(heap, hit)
                else:
                    heapq.heappushpop(heap, hit)
    return [
        [(load(row), score) for score, row in sorted(heap, reverse=True)]
        for heap in hits
    ]


def batch_search(queries, corpus, limit=4, batch_size=4096):
    """One pass over a document stream. Use build_index for repeated queries."""
    import numpy as np
    from itertools import islice

    q, vocab = _questions(queries, limit, batch_size)
    if not vocab:
        return [[] for _ in q]
    it = iter(corpus)
    batches, all_docs, df = [], [], np.zeros(len(vocab), dtype=np.int64)
    while docs := list(islice(it, batch_size)):
        mat = _matrix(
            (Counter(t for t in terms(d.text) if t in vocab) for d in docs), vocab
        )
        df += np.bincount(mat.indices, minlength=len(vocab))
        batches.append((len(all_docs), mat))
        all_docs.extend(docs)
    return _score(q, vocab, len(all_docs), df, batches, limit, all_docs.__getitem__)


def _schema_id(revision):
    if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{64}", revision):
        raise ValueError("expected a SHA256 source revision")
    return hash_text(
        "term-postings/1\n"
        + revision
        + "\n"
        + TOKEN.pattern
        + "\n"
        + LINK.pattern
        + "\n"
        + " ".join(sorted(STOP))
    ).encode()


def build_index(path, corpus, *, revision, validate=None):
    """Build a private Arrow snapshot of raw text and sparse term postings.

    The caller identifies an ordered source snapshot. No executable serialization
    or database service is needed. Only one immutable file is replaced on success.
    """
    import os
    from pathlib import Path
    import tempfile
    import pyarrow as pa

    path = Path(path)
    schema_id = _schema_id(revision)
    if path.is_symlink() or (
        path.exists() and (not path.is_file() or path.stat().st_mode & 0o077)
    ):
        raise ValueError("unsafe search index")
    keys = {}
    vocab = {}
    bodies = []
    locators = []

    def rows():
        for doc in corpus:
            if (
                not isinstance(doc, Document)
                or not doc.key
                or doc.key in keys
                or not doc.text.strip()
            ):
                raise ValueError("unique source IDs and nonempty text required")
            if not isinstance(doc.key, str) or not isinstance(doc.locator, str):
                raise ValueError("source identifiers and locators must be strings")
            keys[doc.key] = None
            bodies.append(doc.text)
            locators.append(doc.locator)
            counts = Counter(terms(doc.text))
            for t in counts:
                if t not in vocab:
                    vocab[t] = len(vocab)
            yield counts

    postings = _matrix(rows(), vocab).tocsc()
    if not keys or not vocab:
        raise ValueError("empty index")
    columns = {}
    for name, data in (
        ("key", pa.array(list(keys), type=pa.string())),
        ("text", pa.array(bodies, type=pa.large_string())),
        ("locator", pa.array(locators, type=pa.string())),
        ("term", pa.array(list(vocab), type=pa.string())),
        ("rows", pa.array(postings.indices)),
        ("offsets", pa.array(postings.indptr)),
        ("tf", pa.array(postings.data)),
    ):
        columns[name] = pa.LargeListArray.from_arrays([0, len(data)], data)
    frame = pa.record_batch(columns, metadata={b"revision": schema_id})
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = tmp.name
    try:
        with pa.OSFile(name, "wb") as out, pa.ipc.new_file(out, frame.schema) as writer:
            writer.write_batch(frame)
        with pa.memory_map(name, "r") as f:
            seal = sha256(f.read_buffer()).digest()
        with open(name, "ab") as f:
            f.write(seal)
            f.flush()
            os.fsync(f.fileno())
        if validate is not None and validate() != revision:
            raise ValueError("source revision changed during build")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)
    return len(keys)


def indexed_search(path, queries, *, revision, limit=4, batch_size=4096):
    """Read the exact top documents from a sealed snapshot without retokenizing."""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    from scipy.sparse import csc_matrix
    from pathlib import Path

    path = Path(path)
    q, vocab = _questions(queries, limit, batch_size)
    expected = _schema_id(revision)
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("private search index required")
    with pa.memory_map(str(path), "r") as source:
        size = source.size() - 32
        if size <= 0:
            raise ValueError("incomplete search index")
        body = source.read_buffer(size)
        if sha256(body).digest() != source.read(32):
            raise ValueError("changed search index")
        reader = pa.ipc.open_file(body)
        if reader.schema.metadata.get(b"revision") != expected:
            raise ValueError("stale search index")
        batch = reader.get_batch(0)
        cols = {
            name: batch.column(i)[0].values
            for i, name in enumerate(reader.schema.names)
        }
        if not vocab:
            return [[] for _ in q]
        total = len(cols["key"])
        lookup = pc.index_in(pa.array(list(vocab)), value_set=cols["term"])
        all_terms = csc_matrix(
            tuple(cols[k].to_numpy() for k in ("tf", "rows", "offsets")),
            shape=(total, len(cols["term"])),
            copy=False,
        )
        # A missing term must still contribute to the query norm. The extra
        # empty column keeps it distinct from any real term in the corpus.
        pointers = np.append(all_terms.indptr, all_terms.indptr[-1])
        expanded = csc_matrix(
            (all_terms.data, all_terms.indices, pointers),
            shape=(total, all_terms.shape[1] + 1),
            copy=False,
        )
        chosen = expanded[:, lookup.fill_null(all_terms.shape[1]).to_numpy()]
        df = np.diff(chosen.indptr).astype(np.int64)
        matches = chosen.tocsr()
        blocks = ((i, matches[i : i + batch_size]) for i in range(0, total, batch_size))

        def load(i):
            return Document(*(cols[k][i].as_py() for k in ("key", "text", "locator")))

        return _score(q, vocab, total, df, blocks, limit, load)


def search_snapshot(path, queries, documents, revision, *, limit=4):
    """Pin the inputs across an atomic build. Recover a stale or damaged cache from L0."""
    current = revision()
    try:
        return indexed_search(path, queries, revision=current, limit=limit)
    except (FileNotFoundError, ValueError):
        # Only the owner-supplied source factory can rebuild a failed cache.
        build_index(path, documents(), revision=current, validate=revision)
    return indexed_search(path, queries, revision=current, limit=limit)


def parquet_search(source, path, queries, *, limit=4):
    """Read text columns from one operator-selected Parquet file without a server."""
    from hashlib import file_digest
    from pathlib import Path
    import pyarrow.parquet as pq

    source = Path(source)
    if (
        source.is_symlink()
        or not source.is_file()
        or source.resolve() == Path(path).resolve()
    ):
        raise ValueError("select a regular Parquet source outside the cache")

    def revision():
        with source.open("rb") as handle:
            return file_digest(handle, "sha256").hexdigest()

    def documents():
        with pq.ParquetFile(source) as table:
            columns = ["id", "text"]
            if "locator" in table.schema_arrow.names:
                columns.append("locator")
            for batch in table.iter_batches(batch_size=4096, columns=columns):
                for row in batch.to_pylist():
                    if (
                        not row.get("id")
                        or not isinstance(row["id"], str)
                        or not isinstance(row.get("text"), str)
                        or not isinstance(row.get("locator", ""), str)
                    ):
                        raise ValueError(
                            "expected id, text and optional locator strings"
                        )
                    yield Document(row["id"], row["text"], row.get("locator", ""))

    return search_snapshot(path, queries, documents, revision, limit=limit)
