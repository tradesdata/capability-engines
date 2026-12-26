"""Build a repository map offline. Runtime visits only buckets for query terms."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile

LANG = {
    ".py": "python",
    ".rs": "rust",
    ".js": "javascript",
    ".mjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "tsx",
}
EXCLUDE = {
    ".git",
    ".venv",
    "node_modules",
    "vendor",
    "target",
    "out",
    "dist",
    "build",
    "__pycache__",
    ".next",
}
WORD = re.compile("[A-Za-z][A-Za-z0-9_]{1,72}")
BUCKETS = 4096
MAGIC = b"CE-MAP1\n"


def stem(word):
    word = word.lower()
    return (
        word[:-1] if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "is", "us")) else word
    )


def keywords(text):
    for token in WORD.findall(re.sub(r"([a-z])([A-Z])", r"\1 \2", text)):
        yield from (stem(word) for word in token.split("_") if len(word) >= 2)


def query_terms(query):
    words = list(
        dict.fromkeys(
            t
            for t in keywords(query)
            if t
            not in {
                "the",
                "with",
                "and",
                "for",
                "from",
                "this",
                "that",
                "what",
                "which",
                "are",
                "how",
                "our",
                "can",
                "you",
                "use",
                "into",
                "about",
                "your",
                "will",
                "should",
                "need",
                "have",
                "get",
                "all",
                "its",
                "has",
                "only",
                "not",
                "any",
                "see",
                "was",
                "new",
            }
        )
    )[:32]
    return list(
        dict.fromkeys(
            words
            + [w.lower() for w in WORD.findall(query) if "_" in w or any(c.isupper() for c in w[1:])][:8]
        )
    )


@lru_cache
def grammar(language):
    from tree_sitter import Language, Parser, Query

    if language == "rust":
        import tree_sitter_rust

        lang = Language(tree_sitter_rust.language())
        defs = [
            "function_item",
            "struct_item",
            "enum_item",
            "trait_item",
            "mod_item",
            "const_item",
            "type_item",
        ]
        refs = ["identifier", "type_identifier", "field_identifier"]
    else:
        if language == "javascript":
            import tree_sitter_javascript

            lang = Language(tree_sitter_javascript.language())
        else:
            import tree_sitter_typescript

            lang = Language(
                (
                    tree_sitter_typescript.language_tsx
                    if language == "tsx"
                    else tree_sitter_typescript.language_typescript
                )()
            )
        defs = ["function_declaration", "class_declaration", "method_definition", "variable_declarator"]
        refs = ["identifier", "property_identifier"]
        if language != "javascript":
            defs += ["interface_declaration", "type_alias_declaration", "enum_declaration"]
            refs += ["type_identifier"]
    return Parser(lang), Query(
        lang, "\n".join([f"({d} name: (_) @def)" for d in defs] + [f"({r}) @ref" for r in refs])
    )


def symbols(filename):
    path = Path(filename)
    buf = path.read_bytes()
    lang = LANG[path.suffix]
    definitions, refs = {}, Counter()

    def add(name, line):
        if WORD.fullmatch(name.strip("_")) and len(name) < 85:
            definitions.setdefault(name, line)

    if lang == "python":
        try:
            root = ast.parse(buf, filename=str(path))
        except (SyntaxError, ValueError):
            return {}, {}, "syntax_error"
        for node in ast.walk(root):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                add(node.name, node.lineno)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                refs[node.id] += 1
            elif isinstance(node, ast.Attribute):
                refs[node.attr] += 1
    else:
        try:
            from tree_sitter import QueryCursor

            parser, query = grammar(lang)
        except ImportError:
            # Explicit lexical degradation for a dependency-free installation.
            for m in re.finditer(
                rb"(?m)^\s*(?:pub |export |async )*(?:fn|function|class|interface|struct|enum|type|const|trait)\s+([a-zA-Z_]\w*)",
                buf,
            ):
                add(m[1].decode(), 1 + buf.count(b"\n", 0, m.start(1)))
            refs.update(WORD.findall(buf.decode("utf8", "replace")))
            return definitions, dict(refs), "lexical"
        root = parser.parse(buf).root_node
        caps = QueryCursor(query).captures(root)
        for node in sorted(caps.get("def", []), key=lambda n: n.start_byte):
            if node.parent and node.parent.type == "variable_declarator":
                # Do not treat every local index, flag or loop variable as a symbol.
                grand = node.parent.parent
                if grand and grand.parent and grand.parent.type not in {"program", "export_statement"}:
                    continue
            add(node.text.decode("utf8", "replace"), node.start_point.row + 1)
        refs.update(n.text.decode("utf8", "replace") for n in caps.get("ref", []))
    for name in definitions:
        refs.pop(name, None)
    return definitions, dict(refs), "ast" if lang == "python" else "tree_sitter"


def files(root):
    root = Path(root).resolve()
    if (root / ".git").exists():
        data = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
        ).decode("utf8", "replace")
        candidates = (root / name for name in data.split("\0") if name)
    else:

        def walk():
            for base, dirs, names in os.walk(root):
                dirs[:] = [n for n in dirs if n not in EXCLUDE and not n.startswith(".")]
                yield from (Path(base) / n for n in names)

        candidates = walk()
    for p in candidates:
        if (
            p.suffix in LANG
            and not EXCLUDE.intersection(p.relative_to(root).parts)
            and p.is_file()
            and not p.is_symlink()
            and p.resolve().is_relative_to(root)
            and 0 < p.stat().st_size <= 4_000_000
            and not p.name.endswith((".min.js", ".d.ts"))
            and not any(c in str(p) for c in "\r\n\t")
        ):
            yield p


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def graph(root, cache, extra=(), workers=1):
    root, cache = Path(root).resolve(), Path(cache)
    areas = [root]
    for folder in extra:
        p = (root / folder).resolve()
        if not p.is_relative_to(root):
            raise ValueError("project outside selected workspace")
        areas.append(p)
    try:
        saved = json.loads(cache.read_bytes())
        if saved.get("root") != str(root) or saved["v"] != 1:
            saved = {}
    except (OSError, KeyError, ValueError):
        saved = {}
    previous = saved.get("files", {})
    new, changed = {}, []
    for p in sorted(set(p for area in areas for p in files(area))):
        name = str(p.relative_to(root))
        st = p.stat()
        stamp = [st.st_mtime_ns, st.st_size, st.st_ino]
        if previous.get(name, [None])[0] == stamp and previous[name][-1] != "lexical":
            new[name] = previous[name]
        else:
            new[name] = [stamp]
            changed.append(name)
    paths = [str(root / name) for name in changed]
    if changes_parallel := (len(changed) > 24 and workers > 1):
        pool = ProcessPoolExecutor(max_workers=min(12, workers))
    try:
        parsed = pool.map(symbols, paths, chunksize=4) if changes_parallel else map(symbols, paths)
        for name, info in zip(changed, parsed, strict=True):
            new[name].extend(info)
    finally:
        if changes_parallel:
            pool.shutdown()
    if changed or previous.keys() != new.keys():
        atomic(cache, json.dumps(dict(root=str(root), v=1, files=new), separators=(",", ":")).encode())
    return new


def rank(records, focus=(), rounds=30):
    """A reference to a definition transfers rank, normalized by source degree."""
    if not records:
        return {}, {}
    owners = defaultdict(list)
    for file, (_, defs, _, _) in records.items():
        for symbol in defs:
            owners[symbol].append(file)
    edges = defaultdict(Counter)
    for file, (_, _, refs, _) in records.items():
        for symbol, count in refs.items():
            targets = owners.get(symbol)
            if not targets or len(targets) > 25:
                continue
            weight = math.sqrt(count) / len(targets)
            for target in targets:
                if file != target:
                    edges[file][target, symbol] += weight
    matrix = {
        f: [(target, name, w / sumrow) for (target, name), w in d.items()]
        for f, d in edges.items()
        if (sumrow := sum(d.values()))
    }
    prior = {file: (12 if file in focus else 1) for file in records}
    factor = sum(prior.values())
    prior = {k: w / factor for k, w in prior.items()}
    scores = prior
    for _ in range(rounds):
        lost = 0.15 + 0.85 * sum(scores[k] for k in records if k not in matrix)
        nxt = {k: lost * v for k, v in prior.items()}
        for f, row in matrix.items():
            for target, _, w in row:
                nxt[target] += 0.85 * scores[f] * w
        delta = sum(abs(scores[k] - nxt[k]) for k in scores)
        scores = nxt
        if delta < 1e-7:
            break
    symbol = Counter()
    for f, row in matrix.items():
        for target, s, w in row:
            symbol[target, s] += scores[f] * w
    return scores, symbol


def entries(records, focus=()):
    scores, ranks = rank(records, focus)
    terms = defaultdict(dict)
    for file, (_, defs, _, _) in records.items():
        best = sorted(defs, key=lambda s: (-ranks[file, s], defs[s]))[:2]
        signatures = ", ".join(f"{d}@{defs[d]}" for d in best)
        path_terms = set(keywords(file))
        filename = set(keywords(Path(file).stem))
        test = 0.5 if ({"test", "tests", "spec"} & path_terms) else 1
        for t in path_terms:
            base = 5.0 if t in filename else 1.75
            terms[t][file] = (test * (base + min(1.5, math.log1p(scores[file] * len(scores)))), signatures)
        for name, line in defs.items():
            if len(name.strip("_")) <= 3:
                continue
            for t in set(keywords(name)) | {name.lower()}:
                base = test * (
                    1.8
                    + 1.4 * (t in path_terms)
                    + 5 * (t == name.lower())
                    + min(1.6, math.log1p(ranks[file, name] * len(scores)))
                )
                if base > terms[t].get(file, (0, ""))[0]:
                    terms[t][file] = (base, f"{name}@{line}")
        # Related identifier uses resolve entry points that do not define a
        # named symbol (route handlers, clients and database adapters).
        used = Counter()
        for label, count in records[file][2].items():
            if "_" in label or not label.islower():
                for key in set(keywords(label)):
                    used[key] += count
        for key, n in used.items():
            if key not in path_terms and (n >= 2 or len(key) > 7):
                terms[key].setdefault(file, (test * (0.6 + min(1.2, math.log1p(n) * 0.35)), signatures))
    result = {}
    for word, paths in terms.items():
        if len(word) > 1:
            weight = 1 + math.log((1 + len(records)) / (1 + len(paths))) * 0.25
            best = sorted(paths, key=lambda f: (-paths[f][0], f))[:32]
            result[word] = [[p, paths[p][1], round(weight * paths[p][0], 3)] for p in best]
    result["!"] = [
        [p, ", ".join(list(records[p][1])[:2]), round(scores[p], 6)]
        for p in sorted(scores, key=scores.get, reverse=True)[:6]
    ]
    return result


def bucket(key):
    return int.from_bytes(sha256(key.encode()).digest()[:2], "big") % BUCKETS


def compile_index(path, data):
    """Immutable lookup file with a fixed-width offset table. No DB setup."""
    shards = [{} for _ in range(BUCKETS)]
    for term, value in data.items():
        shards[bucket(term)][term] = value
    parts = [
        json.dumps(d, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode() for d in shards
    ]
    offsets = [len(MAGIC) + 4 * (BUCKETS + 1)]
    for part in parts:
        offsets.append(offsets[-1] + len(part))
    atomic(path, MAGIC + struct.pack("<" + "I" * len(offsets), *offsets) + b"".join(parts))


def lookup(path, keys):
    result = {}
    with open(path, "rb") as file:
        if file.read(len(MAGIC)) != MAGIC:
            raise ValueError("wrong map format")
        cache = {}
        for k in keys:
            n = bucket(k)
            if n not in cache:
                file.seek(len(MAGIC) + 4 * n)
                a, b = struct.unpack("<II", file.read(8))
                if a > b or b - a > 4_000_000:
                    raise ValueError("invalid map bucket")
                file.seek(a)
                cache[n] = json.loads(file.read(b - a))
            if k in cache[n]:
                result[k] = cache[n][k]
    return result


def navigate(path, query, limit=4):
    keys = query_terms(query)
    hits = lookup(path, keys + ["!"])
    scores = Counter()
    labels = {}
    matches = Counter()
    for key, rows in hits.items():
        if key == "!":
            continue
        for p, label, w in rows:
            scores[p] += w
            matches[p] += 1
            if label and w > labels.get(p, (0, ""))[0]:
                labels[p] = (w, label)
    if not scores:
        return hits.get("!", [])[:limit]
    for p, n in matches.items():
        scores[p] *= math.sqrt(n)
    return [[p, labels.get(p, (0, ""))[1], round(w, 3)] for p, w in scores.most_common(limit)]
