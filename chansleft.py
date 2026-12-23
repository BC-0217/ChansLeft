"""ChansLeft: scoped, read-only file inspection over MCP stdio."""

import argparse
import hashlib
import os
import re
import stat
import time
from collections import defaultdict
from pathlib import Path, PureWindowsPath
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

MAX_FILES = 100_000
MAX_BYTES = 2 * 1024**3
SECONDS = 45
DISPLAY = 40


class Problem(Exception):
    pass


def check(ok, code="unsafe_path"):
    if not ok:
        raise Problem(code)


def regular(path, directory=False):
    s = path.lstat()
    check(not getattr(s, "st_file_attributes", 0) & 1024, "reparse_point")
    check((stat.S_ISDIR if directory else stat.S_ISREG)(s.st_mode), "wrong_type")
    return s


def root_path(value):
    p = Path(value)
    check(p.is_absolute() and not str(value).startswith(("//", "\\\\")))
    check(".." not in p.parts and p.parent != p)
    for ancestor in reversed([p, *p.parents]):
        regular(ancestor, True)
    return p.resolve(strict=True)


def parts(value):
    check(0 < len(value) <= 1024 and "\\" not in value and ":" not in value)
    items = value.split("/")
    check(len(items) <= 48, "depth_limit")
    for item in items:
        check(
            item
            and not item.endswith((" ", "."))
            and not PureWindowsPath(item).is_reserved()
        )
        check(all(c.isprintable() for c in item))
    return items


def stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_nlink


class Scan:
    def __init__(self, root):
        self.root = root
        self.deadline = time.monotonic() + SECONDS
        self.entries = self.hashed = 0

    def tick(self):
        check(time.monotonic() < self.deadline, "time_limit")
        check(self.entries <= MAX_FILES, "entry_limit")

    def locate(self, base, name, directory=False):
        p = base
        regular(p, True)
        if name != "." or not directory:
            seq = parts(name)
            for i, item in enumerate(seq):
                p = p / item
                regular(p, directory or i < len(seq) - 1)
        check(p.resolve(strict=True).is_relative_to(self.root))
        return p

    def tree(self, folder):
        base = self.locate(self.root, folder, True)
        found = {}

        def walk(path, prefix):
            before = regular(path, True)
            with os.scandir(path) as stream:
                for entry in stream:
                    self.entries += 1
                    self.tick()
                    name = prefix + entry.name
                    parts(name)
                    if entry.is_dir(follow_symlinks=False):
                        walk(Path(entry.path), name + "/")
                    else:
                        found[name] = regular(Path(entry.path))
            check(stamp(before) == stamp(regular(path, True)), "unstable")

        walk(base, "")
        return base, found

    def digest(self, base, name, initial=None):
        self.tick()
        p = self.locate(base, name)
        s = regular(p)
        check(initial is None or stamp(initial) == stamp(s), "unstable")
        check(s.st_nlink == 1, "hardlink")
        check(self.hashed + s.st_size <= MAX_BYTES, "byte_limit")
        h = hashlib.sha256()
        with p.open("rb") as f:
            check(stamp(os.fstat(f.fileno())) == stamp(s), "unstable")
            while block := f.read(1024**2):
                self.tick()
                self.hashed += len(block)
                check(self.hashed <= MAX_BYTES, "byte_limit")
                h.update(block)
            check(stamp(os.fstat(f.fileno())) == stamp(s), "unstable")
        check(stamp(regular(p)) == stamp(s), "unstable")
        return h.hexdigest()


def run(root, task):
    scan = Scan(root)
    try:
        result = task(scan)
        scan.tick()
        return dict(complete=True, errors=[], limit_hit=False, **result)
    except (OSError, Problem, ValueError, RuntimeError) as e:
        code = str(e) if isinstance(e, Problem) else type(e).__name__
        return dict(
            complete=False,
            status="unknown",
            errors=[code],
            limit_hit=code.endswith("_limit"),
            truncated=True,
        )


def report(status, rows, **extra):
    return dict(
        status=status,
        count=len(rows),
        items=rows[:DISPLAY],
        truncated=len(rows) > DISPLAY,
        **extra,
    )


def usage_task(scan, folder):
    _, files = scan.tree(folder)
    totals = defaultdict(int)
    for name, s in files.items():
        group = name.split("/")[0] if "/" in name else "."
        totals[group] += s.st_size
    rows = sorted(totals.items(), key=lambda r: (-r[1], r[0]))
    return report(
        "measured", rows, files=len(files), logical_bytes=sum(totals.values())
    )


def duplicate_task(scan, folder, source=None):
    base, files = source or scan.tree(folder)
    sizes = defaultdict(list)
    groups = defaultdict(list)
    skipped = 0
    for name, s in files.items():
        if s.st_nlink != 1:
            skipped += 1
        else:
            sizes[s.st_size].append(name)
    for names in sizes.values():
        if len(names) > 1:
            for name in names:
                groups[scan.digest(base, name, files[name])].append(name)
    rows = [
        dict(sha256=h, files=len(g), sample=sorted(g)[:4])
        for h, g in sorted(groups.items())
        if len(g) > 1
    ]
    return report(
        "grouped",
        rows,
        excluded_links=skipped,
        duplicate_logical_bytes=sum(
            files[g[0]].st_size * (len(g) - 1) for g in groups.values()
        ),
    )


def diff_task(scan, left, right):
    a, x = scan.tree(left)
    b, y = scan.tree(right)
    rows = []
    for name in sorted(x.keys() | y.keys()):
        if name not in x:
            rows.append((name, "right_only"))
        elif name not in y:
            rows.append((name, "left_only"))
        elif x[name].st_size != y[name].st_size or scan.digest(
            a, name, x[name]
        ) != scan.digest(b, name, y[name]):
            rows.append((name, "changed"))
    return report("different" if rows else "identical", rows)


def manifest_task(scan, expected):
    check(0 < len(expected) <= 1000, "manifest_limit")
    seen = set()
    rows = []
    for path, value in sorted(expected.items()):
        check(re.fullmatch("[0-9a-fA-F]{64}", value), "bad_digest")
        check(path.casefold() not in seen, "ambiguous_path")
        seen.add(path.casefold())
        if scan.digest(scan.root, path) != value.lower():
            rows.append(path)
    return report("mismatch" if rows else "verified", rows, checked=len(seen))


def server(root, engine=None):
    app = FastMCP("ChansLeft", log_level="WARNING")
    hints = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )

    if engine is not None:
        engine.install(app)
        if not {"disk", "file"}.issubset(engine.modules):
            return app

    @app.tool(annotations=hints)
    def disk_usage(folder: str = ".") -> dict[str, Any]:
        """Logical bytes by top-level directory; hardlinks count per path. Relative paths only."""
        return run(root, lambda s: usage_task(s, folder))

    @app.tool(annotations=hints)
    def find_duplicates(folder: str = ".") -> dict[str, Any]:
        """Group single-link files by size and SHA-256. Never implies safe deletion."""
        return run(root, lambda s: duplicate_task(s, folder))

    @app.tool(annotations=hints)
    def tree_diff(left: str, right: str) -> dict[str, Any]:
        """Compare relative file paths and bytes. Ignores empty directories and metadata."""
        return run(root, lambda s: diff_task(s, left, right))

    @app.tool(annotations=hints)
    def verify_manifest(expected: dict[str, str]) -> dict[str, Any]:
        """Verify only the listed relative paths against SHA-256 hex. Extras not checked."""
        return run(root, lambda s: manifest_task(s, expected))

    return app


def main():
    import json
    import sys

    from leftkit.engine import Engine, schema

    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--policy")
    parser.add_argument("--host-metrics", action="store_true")
    parser.add_argument("--ffmpeg")
    parser.add_argument("--modules", help="Comma separated IDs")
    parser.add_argument(
        "--state", help="Optional trusted out-of-root SQLite cache path"
    )
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--call")
    parser.add_argument("--args", default="{}")
    try:
        args = parser.parse_args()
        root = root_path(args.root)
        modules = args.modules.split(",") if args.modules else None
        engine = Engine(
            root, args.policy, args.host_metrics, args.ffmpeg, modules, args.state
        )
    except Exception:
        parser.error("Invalid root, profile, policy or cache")
    if args.list:
        print(json.dumps([schema(k) for k in engine.names]))
    elif args.call:
        result = engine.execute(args.call, json.loads(args.args))
        if "result_id" in result:
            chunks = []
            while True:
                chunks.append(result["json_fragment"])
                if result["next_offset"] is None:
                    break
                result = engine.page(result["result_id"], result["next_offset"])
            result = json.loads("".join(chunks))
        print(json.dumps(result))
        sys.exit(0 if result["complete"] else 2)
    else:
        server(root, engine).run(transport="stdio")


if __name__ == "__main__":
    main()
