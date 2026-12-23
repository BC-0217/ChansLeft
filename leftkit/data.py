import csv
import io
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

import yaml
from defusedxml import ElementTree

from chansleft import check

from .common import MIB, encode, ops, text, unique


class Safe(yaml.SafeLoader):
    depth = 0

    def compose_node(self, parent, index):
        check(not self.check_event(yaml.AliasEvent), "yaml_alias")
        self.depth += 1
        check(self.depth < 50, "depth_limit")
        node = super().compose_node(parent, index)
        self.depth -= 1
        return node

    def construct_mapping(self, node, deep=False):
        return unique(
            (self.construct_object(k, deep), self.construct_object(v, deep))
            for k, v in node.value
        )


def records(s, path, encoding):
    content = text(s.read(path, 2 * MIB), encoding)
    ext = Path(path).suffix.lower()
    if ext in (".csv", ".tsv"):
        reader = csv.DictReader(
            io.StringIO(content, newline=""),
            delimiter="," if ext == ".csv" else "\t",
            strict=True,
        )
        check(
            reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames),
            "headers",
        )
        rows = []
        for r in reader:
            check(None not in r and None not in r.values(), "malformed_row")
            rows.append(r)
    elif ext in (".jsonl", ".ndjson"):
        rows = [
            json.loads(v, object_pairs_hook=unique)
            for v in content.splitlines()
            if v.strip()
        ]
    elif ext in (".yml", ".yaml"):
        rows = yaml.load(content, Loader=Safe)
    elif ext == ".xml":
        root = ElementTree.fromstring(content, forbid_dtd=True)
        rows = []
        for e in root:
            check(not any(len(el) for el in e), "nested_xml")
            rows.append(unique([*e.attrib.items(), *((el.tag, el.text) for el in e)]))
    else:
        check(ext == ".json", "format")
        rows = json.loads(content, object_pairs_hook=unique)
    if isinstance(rows, dict):
        rows = [rows]
    check(
        isinstance(rows, list)
        and len(rows) <= 50000
        and all(
            isinstance(r, dict) and all(isinstance(k, str) for k in r) for r in rows
        ),
        "table_required",
    )
    check(len(encode(rows)) <= 6 * MIB, "table_limit")
    return rows


@ops(
    "data",
    "query profile columns count missing duplicates distinct frequencies aggregate sort group_sum validate select convert head tail",
    "JSON/JSONL/CSV/TSV/flat XML/YAML tables. Exact where map; column for stats; required names for validate; format json,csv,jsonl,yaml.",
)
def table(
    s,
    op,
    path: str,
    column: str = "",
    where: dict | None = None,
    columns: list[str] | None = None,
    required: list[str] | None = None,
    types: dict[str, str] | None = None,
    format: str = "json",
    encoding: str = "utf-8-sig",
    limit: int = 50,
):
    rows = records(s, path, encoding)
    check(1 <= limit <= 50000, "row_limit")
    keys = sorted({k for row in rows for k in row})
    check(len(keys) <= 1000, "column_limit")
    if where:
        check(len(where) <= 32 and set(where) <= set(keys), "unknown_filter")
        rows = [
            row
            for row in rows
            if all(k in row and row[k] == v for k, v in where.items())
        ]
    if op == "columns":
        return keys
    if op == "count":
        return len(rows)
    if op == "profile":
        return dict(
            rows=len(rows),
            columns=keys,
            types={k: sorted(v) for k, v in types_of(rows).items()},
        )
    if op in ("missing", "validate"):
        fields = required or ([column] if column else keys)
        check(fields and len(rows) * len(fields) <= 500000, "column_limit")
        bad = [
            i
            for i, row in enumerate(rows)
            if any(row.get(k) in (None, "") for k in fields)
        ]
        kinds = {
            "string": (str,),
            "integer": (int,),
            "number": (float, int),
            "boolean": (bool,),
            "object": (dict,),
            "array": (list,),
            "null": (type(None),),
        }
        types = types or {}
        check(set(types.values()) <= set(kinds) and len(types) <= 128, "invalid_types")
        wrong = [
            i
            for i, row in enumerate(rows)
            if any(k in row and type(row[k]) not in kinds[v] for k, v in types.items())
        ]
        return dict(valid=not bad and not wrong, missing_rows=bad, type_errors=wrong)
    if op in ("head", "tail"):
        return rows[:limit] if op == "head" else rows[-limit:]
    if op in ("select", "query", "convert"):
        if columns:
            check(set(columns) <= set(keys), "unknown_column")
            rows = [{k: r[k] for k in columns if k in r} for r in rows]
        if op != "convert":
            return rows
        if format == "json":
            return encode(rows).decode()
        if format == "jsonl":
            return "\n".join(encode(r).decode() for r in rows)
        if format == "yaml":
            return yaml.safe_dump(rows, allow_unicode=True)
        check(format == "csv", "format")
        check(len(rows) * len(columns or keys) <= 500000, "column_limit")
        out = io.StringIO()
        writer = csv.DictWriter(out, columns or keys)
        writer.writeheader()
        writer.writerows(rows)
        return out.getvalue()
    check(column in keys and all(column in r for r in rows), "column_required")
    vals = [r[column] for r in rows]
    if op == "aggregate":
        nums = list(map(float, vals))
        return dict(
            min=min(nums),
            max=max(nums),
            sum=sum(nums),
            mean=statistics.mean(nums),
            median=statistics.median(nums),
        )
    if op == "sort":
        return sorted(rows, key=lambda r: r[column])
    if op == "group_sum":
        check(columns and len(columns) == 1, "one_value_column")
        sums = Counter()
        for r in rows:
            sums[encode(r[column]).decode()] += float(r[columns[0]])
        return sums
    counts = Counter(encode(x).decode() for x in vals)
    if op == "frequencies":
        return counts.most_common()
    return [json.loads(k) for k, v in counts.items() if op == "distinct" or v > 1]


def types_of(rows):
    out = defaultdict(set)
    for r in rows:
        for k, v in r.items():
            out[k].add(type(v).__name__)
    return out


@ops("data", "compare", "Compare rows by index; returns zero-based changed indices.")
def compare(s, op, left: str, right: str, encoding: str = "utf-8-sig"):
    x, y = [records(s, p, encoding) for p in (left, right)]
    return [
        i
        for i in range(max(len(x), len(y)))
        if i >= min(len(x), len(y)) or x[i] != y[i]
    ]


@ops(
    "data",
    "detect_encoding",
    "Detect a BOM or strictly decodable UTF-8. Does not guess ambiguous legacy encodings.",
)
def detect(s, op, path: str):
    b = s.read(path)
    if b.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if b.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        b.decode()
        return "utf-8"
    except UnicodeError:
        return "unknown"


LEVEL = re.compile(
    r"\b(DEBUG|INFO|WARN(?:ING)?|ERROR|FATAL|CRITICAL|EXCEPTION|TRACE)\b", re.I
)
DATE = re.compile(r"\b\d{4}-\d\d-\d\d[ T]\d\d")
SECRET = re.compile(r"(?i)\b(password|secret|authorization|token|cookie|api[-_]?key)\b")


@ops(
    "log",
    "summary errors warnings tail head search context timeline patterns repeated exceptions redact",
    "Line-based log inspection. Search is literal. Secret-like lines suppressed heuristically; use only shareable logs.",
)
def logs(
    s, op, path: str, needle: str = "", limit: int = 30, encoding: str = "utf-8-sig"
):
    check(1 <= limit <= 500 and len(needle) <= 256, "input_limit")
    lines = text(s.read(path, 4 * MIB), encoding).splitlines()
    check(len(lines) <= 100000, "line_limit")
    levels = Counter()
    hours = Counter()
    patterns = Counter()
    indexes = set()
    if op in ("search", "context"):
        check(needle, "missing_needle")
    for i, line in enumerate(lines):
        if SECRET.search(line):
            line = lines[i] = "[redacted]"
        match = LEVEL.search(line)
        level = match[1].upper() if match else "OTHER"
        levels[level] += 1
        date = DATE.search(line)
        if date:
            hours[date[0]] += 1
        if op in ("patterns", "repeated"):
            patterns[re.sub(r"\d+", "#", line) if op == "patterns" else line] += 1
        if op == "errors" and level in ("ERROR", "EXCEPTION", "FATAL", "CRITICAL"):
            indexes.add(i)
        if op == "warnings" and level.startswith("WARN"):
            indexes.add(i)
        if op == "exceptions" and any(
            x in line.lower() for x in ("exception", "traceback", "error:")
        ):
            indexes.add(i)
        if op in ("search", "context") and needle.casefold() in line.casefold():
            indexes.update(
                range(max(i - 2, 0), min(i + 3, len(lines))) if op == "context" else [i]
            )
    if op == "summary":
        return dict(lines=len(lines), levels=levels)
    if op == "timeline":
        return sorted(hours.items())
    if op == "patterns":
        return patterns.most_common(limit)
    if op == "repeated":
        return [(k, v) for k, v in patterns.most_common(limit) if v > 1]
    if op == "head":
        return lines[:limit]
    if op == "tail":
        return lines[-limit:]
    if op == "redact":
        return lines
    return [(i + 1, lines[i]) for i in sorted(indexes)]
