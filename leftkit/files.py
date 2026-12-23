import difflib
import fnmatch
import hashlib
import os
import time
from collections import Counter, defaultdict
from pathlib import Path

from chansleft import check, parts, regular, stamp

from .common import encode, ops, text


def meta(s):
    return dict(bytes=s.st_size, modified_ns=s.st_mtime_ns, links=s.st_nlink)


@ops(
    "file",
    "hash_files stat compare_files text_diff common_prefix",
    "Hash or stat paths, compare two files or show bounded text differences.",
)
def direct(s, op, paths: list[str]):
    check(1 <= len(paths) <= 1000, "paths_limit")
    if op == "stat":
        return {p: meta(regular(s.locate(s.root, p))) for p in paths}
    if op == "hash_files":
        return {p: s.digest(s.root, p) for p in paths}
    check(len(paths) == 2, "need_pair")
    if op == "compare_files":
        return {"equal": s.digest(s.root, paths[0]) == s.digest(s.root, paths[1])}
    a, b = [s.read(p, 256 * 1024) for p in paths]
    if op == "common_prefix":
        return {"bytes": len(os.path.commonprefix([a, b]))}
    x, y = text(a).splitlines(keepends=True), text(b).splitlines(keepends=True)
    check(max(len(x), len(y)) <= 3000, "line_limit")
    return list(difflib.unified_diff(x, y, *paths))


@ops(
    "file",
    "create_manifest fingerprint list empty_files newest oldest largest extensions hardlinks case_conflicts",
    "Inspect a tree. SHA-256 manifest paths are relative to root. Fingerprint hashes the sorted map.",
)
def inspect_tree(s, op, folder: str = "."):
    base, files = s.files(folder)
    if op in ("create_manifest", "fingerprint"):
        manifest = {
            (base / n).relative_to(s.root).as_posix(): s.digest(base, n, i)
            for n, i in files.items()
        }
        return (
            manifest
            if op == "create_manifest"
            else {"sha256": hashlib.sha256(encode(manifest)).hexdigest()}
        )
    if op == "extensions":
        return Counter(Path(n).suffix.lower() for n in files)
    if op == "case_conflicts":
        groups = defaultdict(list)
        for n in files:
            groups[n.casefold()].append(n)
        return [g for g in groups.values() if len(g) > 1]
    rows = [
        dict(path=n, **meta(i))
        for n, i in files.items()
        if (op != "empty_files" or not i.st_size)
        and (op != "hardlinks" or i.st_nlink > 1)
    ]
    if op in ("newest", "oldest", "largest"):
        rows.sort(
            key=lambda x: x["bytes" if op == "largest" else "modified_ns"],
            reverse=op != "oldest",
        )
    return rows


@ops("file", "glob", "Filter relative file paths by a case-sensitive shell wildcard.")
def glob_files(s, op, pattern: str, folder: str = "."):
    check(0 < len(pattern) <= 128)
    return [n for n in s.files(folder)[1] if fnmatch.fnmatchcase(n, pattern)]


@ops(
    "disk",
    "snapshot cleanup_plan by_type by_age by_size unique_bytes by_folder largest_folders cache_candidates",
    "Metadata and logical byte counts. Cleanup is advisory only; no file is ever removed.",
)
def disk(s, op, folder: str = "."):
    base, files = s.files(folder)
    if op == "snapshot":
        return {n: meta(i) for n, i in files.items()}
    if op == "unique_bytes":
        check(all(i.st_ino for i in files.values()), "unknown_identity")
        distinct = {(i.st_dev, i.st_ino): i.st_size for i in files.values()}
        return dict(
            unique_bytes=sum(distinct.values()),
            unique_files=len(distinct),
            paths=len(files),
        )
    if op in ("cleanup_plan", "cache_candidates"):
        from chansleft import duplicate_task

        cache = [
            n
            for n in files
            if set(Path(n).parts[:-1])
            & {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
        ]
        if op == "cache_candidates":
            return cache
        return dict(
            advisory_only=True,
            cache_files=len(cache),
            cache_bytes=sum(files[n].st_size for n in cache),
            sample=cache[:20],
            duplicates=duplicate_task(s, folder, (base, files)),
        )
    groups = Counter()
    for n, i in files.items():
        if op == "by_type":
            key = Path(n).suffix.lower()
        elif op == "by_age":
            age = (time.time() - i.st_mtime) / 86400
            key = next(
                (str(day) + "d" for day in (1, 7, 30, 90, 365) if age < day), "older"
            )
        elif op == "by_size":
            key = str(i.st_size.bit_length()) + " bits"
        else:
            key = Path(n).parent.as_posix()
        groups[key] += i.st_size
    return groups.most_common(20 if op == "largest_folders" else None)


@ops(
    "disk",
    "diff_snapshots growth",
    "Compare two disk.snapshot maps. Negative deltas represent decreases.",
)
def changes(s, op, before: dict, after: dict):
    rows = []
    for n in sorted(before.keys() | after.keys()):
        if before.get(n) == after.get(n):
            continue
        delta = after.get(n, {}).get("bytes", 0) - before.get(n, {}).get("bytes", 0)
        if op != "growth" or delta > 0:
            rows.append(
                dict(
                    path=n,
                    delta=delta,
                    state="new"
                    if n not in before
                    else "removed"
                    if n not in after
                    else "changed",
                )
            )
    return sorted(rows, key=lambda x: -x["delta"])


@ops("disk", "free_space", "Filesystem capacity for the configured root.")
def capacity(s, op):
    import shutil

    return shutil.disk_usage(s.root)._asdict()


@ops(
    "file",
    "incremental_manifest",
    "Optional state DB. Reuse metadata-matched hashes for triage only, never authoritative verification.",
)
def incremental(s, op, folder: str = "."):
    check(s.engine.state is not None, "cache_disabled")
    base, files = s.files(folder)
    result = {}
    hits = 0
    for n, i in files.items():
        s.tick()
        check(i.st_nlink == 1, "hardlink")
        key = hashlib.sha256(encode([str(base), n, stamp(i)])).hexdigest()
        value = s.engine.cached(key)
        if value:
            hits += 1
        else:
            value = s.digest(base, n, i)
            s.engine.cached(key, value)
        result[n] = value
    return dict(advisory_only=True, hits=hits, manifest=result)


@ops(
    "file",
    "verify_absence",
    "Check that relative paths are absent; inaccessible parents never count as absent.",
)
def absence(s, op, paths: list[str]):
    check(0 < len(paths) <= 1000, "paths_limit")
    present = []
    for path in paths:
        seq = parts(path)
        current = s.root
        for i, name in enumerate(seq):
            s.tick()
            regular(current, True)
            current = current / name
            try:
                current.lstat()
            except FileNotFoundError:
                break
            if i == len(seq) - 1:
                present.append(path)
    return dict(absent=not present, present=present)


@ops(
    "file",
    "verify_copy",
    "Verify source files at destination by SHA-256. Destination extras allowed.",
)
def verify_copy(s, op, source: str, destination: str):
    a, files = s.files(source)
    b, other = s.files(destination)
    check(files, "empty_source")
    missing = sorted(files.keys() - other.keys())
    changed = [
        n
        for n in files
        if n in other and s.digest(a, n, files[n]) != s.digest(b, n, other[n])
    ]
    return dict(
        verified=not missing and not changed,
        missing=missing,
        changed=changed,
        extra=len(other.keys() - files.keys()),
    )
