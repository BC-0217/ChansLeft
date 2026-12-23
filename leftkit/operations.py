import http.client
import json
import platform
import re
import shutil
import ssl
import subprocess
import time
import tomllib
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from chansleft import check, regular

from .common import MIB, ops, text, unique


def load_policy(path):
    if not path:
        return {}, {}
    p = Path(path)
    check(p.is_absolute() and regular(p).st_size <= 65536, "policy")
    config = tomllib.loads(p.read_text(encoding="utf-8-sig"))
    check(set(config) <= {"build", "health"}, "policy")
    builds = config.get("build", {})
    targets = config.get("health", {})
    for key, argv in builds.items():
        check(
            re.fullmatch(r"[a-z0-9_-]+", key)
            and isinstance(argv, list)
            and argv
            and all(isinstance(x, str) for x in argv),
            "policy",
        )
        exe = Path(argv[0])
        check(
            exe.is_absolute()
            and exe.is_file()
            and exe.suffix.lower() not in (".bat", ".cmd"),
            "policy",
        )
    for key, url in targets.items():
        u = urlsplit(url)
        check(
            re.fullmatch(r"[a-z0-9_-]+", key)
            and u.hostname
            and not u.username
            and not u.password
            and not u.fragment
            and not u.query
            and "@" not in u.netloc,
            "policy",
        )
        check(
            u.scheme == "https"
            or (u.scheme == "http" and u.hostname in ("127.0.0.1", "::1")),
            "policy",
        )
    return builds, targets


@ops(
    "build",
    "profiles",
    "List preconfigured build IDs. No command lines or environment exposed.",
)
def profiles(s, op):
    return sorted(s.engine.builds)


@ops(
    "build",
    "run",
    "Opt-in only. Run an operator-defined argv without shell or AI parameters. May modify files.",
)
def build(s, op, profile: str):
    import psutil

    check(profile in s.engine.builds, "build_not_allowed")
    start = time.monotonic()
    with s.engine.build_lock:
        s.tick()
        proc = psutil.Popen(
            s.engine.builds[profile],
            cwd=s.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
        try:
            while proc.poll() is None:
                s.tick()
                time.sleep(0.1)
        finally:
            if proc.poll() is None:
                try:
                    children = proc.children(recursive=True)
                except psutil.Error:
                    children = []
                for child in [*reversed(children), proc]:
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                proc.wait(timeout=3)
        return dict(
            success=proc.returncode == 0,
            exit_code=proc.returncode,
            seconds=round(time.monotonic() - start, 3),
        )


@ops(
    "build",
    "artifacts stale required size_budget inventory",
    "Inspect build outputs by suffix, timestamp, required filenames and total logical byte budget. Paths relative to folder.",
)
def artifact(
    s,
    op,
    folder: str = ".",
    suffixes: list[str] | None = None,
    required: list[str] | None = None,
    sources: list[str] | None = None,
    max_bytes: int = 0,
):
    _, files = s.files(folder)
    rows = {
        n: i for n, i in files.items() if not suffixes or Path(n).suffix in suffixes
    }
    if op == "artifacts":
        return list(rows)
    if op == "inventory":
        return Counter(Path(n).suffix.lower() for n in rows)
    if op == "required":
        check(required, "required_names")
        return dict(missing=sorted(set(required) - set(files)))
    if op == "stale":
        check(sources and len(sources) <= 1000, "source_list")
        newest = max(regular(s.locate(s.root, p)).st_mtime_ns for p in sources)
        return [n for n, i in rows.items() if i.st_mtime_ns < newest]
    check(max_bytes > 0, "budget")
    total = sum(i.st_size for i in rows.values())
    return dict(bytes=total, within_budget=total <= max_bytes)


@ops(
    "build",
    "junit compiler_errors wheel_metadata",
    "Inspect JUnit results, common compiler diagnostics or metadata of a ZIP-compatible wheel.",
)
def results(s, op, path: str):
    if op == "wheel_metadata":
        from email.parser import BytesParser

        from .media import zip_index

        z, files = zip_index(s, path)
        with z:
            names = [n for n in files if n.endswith(".dist-info/METADATA")]
            check(len(names) == 1, "metadata")
            msg = BytesParser().parsebytes(z.read(names[0]), headersonly=True)
            return dict(
                name=msg["Name"],
                version=msg["Version"],
                requires=msg.get_all("Requires-Dist", []),
            )
    if op == "compiler_errors":
        from .data import logs

        rows = logs(s, "redact", path)
        return [
            (i + 1, v)
            for i, v in enumerate(rows)
            if re.search(r"\b(error|fatal|warning)\b", v, re.I)
        ]
    from defusedxml.ElementTree import fromstring

    tree = fromstring(s.read(path, 2 * MIB), forbid_dtd=True)
    check(tree.tag in ("testsuite", "testsuites"), "junit")
    cases = list(tree.iter("testcase"))
    return dict(
        tests=len(cases),
        failed=[
            c.get("name")
            for c in cases
            if c.find("failure") is not None or c.find("error") is not None
        ],
        skipped=sum(c.find("skipped") is not None for c in cases),
    )


@ops(
    "server", "health_profiles", "List operator-approved GET targets by name, not URL."
)
def endpoints(s, op):
    return sorted(s.engine.targets)


@ops(
    "server",
    "health latency tls_expiry",
    "One GET to a fixed policy ID. No redirects, proxy, cookies, response body or custom headers.",
)
def probe(s, op, profile: str):
    check(profile in s.engine.targets, "health_not_allowed")
    target = urlsplit(s.engine.targets[profile])
    tls = target.scheme == "https"
    check(tls or op != "tls_expiry", "tls_required")
    conn = (http.client.HTTPSConnection if tls else http.client.HTTPConnection)(
        target.hostname, target.port, timeout=5
    )
    start = time.monotonic()
    try:
        conn.connect()
        if op == "tls_expiry":
            expires = ssl.cert_time_to_seconds(conn.sock.getpeercert()["notAfter"])
            return dict(
                expires=expires, remaining_days=int((expires - time.time()) // 86400)
            )
        conn.request("GET", target.path or "/")
        with conn.getresponse() as resp:
            ms = round(1000 * (time.monotonic() - start), 2)
            if op == "latency":
                return dict(milliseconds=ms)
            return dict(
                status=resp.status, healthy=200 <= resp.status < 300, milliseconds=ms
            )
    finally:
        conn.close()


@ops(
    "server",
    "cpu memory disk uptime platform summary",
    "Local aggregate host metrics. Requires explicit --host-metrics; no process or network identifiers.",
)
def host(s, op):
    check(s.engine.metrics, "metrics_disabled")
    import psutil

    metrics = {
        "cpu": lambda: dict(
            logical=psutil.cpu_count(), percent=psutil.cpu_percent(interval=0.15)
        ),
        "memory": lambda: psutil.virtual_memory()._asdict(),
        "disk": lambda: shutil.disk_usage(s.root)._asdict(),
        "uptime": lambda: dict(seconds=int(time.time() - psutil.boot_time())),
        "platform": lambda: dict(system=platform.system(), machine=platform.machine()),
    }
    if op == "summary":
        return {k: f() for k, f in metrics.items()}
    return metrics[op]()


@ops(
    "server",
    "report thresholds",
    "Evaluate a local JSON report with numeric cpu_percent, memory_percent, disk_percent and optional healthy bool.",
)
def evaluate(s, op, path: str, threshold: float = 90):
    d = json.loads(text(s.read(path, MIB)), object_pairs_hook=unique)
    fields = ["cpu_percent", "memory_percent", "disk_percent"]
    check(
        0 < threshold <= 100
        and all(type(d[k]) in (int, float) and 0 <= d[k] <= 100 for k in fields)
        and type(d.get("healthy", True)) is bool,
        "report",
    )
    alarms = [k for k in fields if d[k] >= threshold]
    if op == "thresholds":
        return alarms
    return dict(
        healthy=not alarms and d.get("healthy", True),
        alarms=alarms,
        metrics={k: d[k] for k in fields},
    )
