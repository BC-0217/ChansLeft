import asyncio
import inspect
import secrets
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mcp.types import ToolAnnotations
from pydantic import TypeAdapter

from chansleft import (
    Problem,
    check,
    diff_task,
    duplicate_task,
    manifest_task,
    usage_task,
)

from . import data, files, media, operations  # noqa: F401
from .common import MIB, OPS, Session, encode, fail

BASE = {
    "disk.usage": (usage_task, "Logical bytes by top-level folder."),
    "file.find_duplicates": (duplicate_task, "Find duplicate files."),
    "file.tree_diff": (diff_task, "Compare file paths and SHA-256."),
    "file.verify_manifest": (manifest_task, "Verify expected SHA-256 map."),
}


def classic(s, op, folder: str = "."):
    return BASE[op][0](s, folder)


def compare(s, op, left: str, right: str):
    return diff_task(s, left, right)


def verify(s, op, expected: dict[str, str]):
    return manifest_task(s, expected)


for name, (_, help_text) in BASE.items():
    OPS[name] = (
        compare
        if name == "file.tree_diff"
        else verify
        if name == "file.verify_manifest"
        else classic,
        help_text,
    )


def schema(key):
    fn, description = OPS[key]
    fields = {}
    for p in list(inspect.signature(fn).parameters.values())[2:]:
        field = TypeAdapter(p.annotation).json_schema()
        if p.default is not inspect.Parameter.empty:
            field["default"] = p.default
        else:
            field["required"] = True
        fields[p.name] = field
    return dict(operation=key, description=description, arguments=fields)


class Engine:
    def __init__(
        self, root, policy=None, metrics=False, ffmpeg=None, modules=None, state=None
    ):
        self.root = root
        self.builds, self.targets = operations.load_policy(policy)
        self.metrics = metrics
        self.ffmpeg = ffmpeg
        if ffmpeg:
            check(Path(ffmpeg).is_absolute() and Path(ffmpeg).is_file(), "ffmpeg_path")
        self.modules = {
            k.split(".")[0] for k in OPS if not modules or k.split(".")[0] in modules
        }
        self.names = sorted(k for k in OPS if not modules or k.split(".")[0] in modules)
        check(self.names, "empty_profile")
        self.lock = threading.RLock()
        self.build_lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.jobs = {}
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.execute("CREATE TABLE pages(id TEXT PRIMARY KEY,data BLOB)")
        self.state = None
        if state:
            p = Path(state)
            check(
                p.is_absolute() and not p.resolve().is_relative_to(root), "unsafe_state"
            )
            self.state = sqlite3.connect(p, check_same_thread=False)
            self.state.execute(
                "CREATE TABLE IF NOT EXISTS digests(id TEXT PRIMARY KEY, hash TEXT)"
            )
            self.state.commit()

    def cached(self, key, value=None):
        with self.lock:
            if value is None:
                row = self.state.execute(
                    "SELECT hash FROM digests WHERE id=?", (key,)
                ).fetchone()
                return row[0] if row else None
            self.state.execute(
                "INSERT OR REPLACE INTO digests VALUES(?,?)", (key, value)
            )
            self.state.commit()

    def page(self, ref, offset=0, budget=12000):
        with self.lock:
            r = self.db.execute("SELECT data FROM pages WHERE id=?", (ref,)).fetchone()
        if not r or offset < 0 or not 256 <= budget <= 64000:
            return fail("invalid_page")
        raw = r[0].decode()
        if offset >= len(raw):
            return fail("invalid_offset")
        fragment = raw[offset : offset + budget]
        end = offset + len(fragment)
        return dict(
            complete=True,
            errors=[],
            limit_hit=False,
            result_id=ref,
            json_fragment=fragment,
            next_offset=end if end < len(raw) else None,
            truncated=end < len(raw),
        )

    def present(self, result, budget):
        raw = encode(result)
        check(len(raw) <= 12 * MIB, "output_limit")
        if len(raw) <= budget:
            return result
        ref = secrets.token_hex(12)
        with self.lock:
            self.db.execute("INSERT INTO pages VALUES(?,?)", (ref, raw))
            self.db.execute(
                "DELETE FROM pages WHERE rowid NOT IN (SELECT rowid FROM pages ORDER BY rowid DESC LIMIT 16)"
            )
            self.db.commit()
        page = self.page(ref, 0, budget)
        page["complete"] = result["complete"]
        return page

    def execute(self, operation, arguments=None, budget=12000, cancel=None):
        try:
            check(operation in self.names, "unknown_operation")
            check(256 <= budget <= 64000, "budget_limit")
            args = {} if arguments is None else arguments
            check(
                isinstance(args, dict) and len(encode(args)) <= 8 * MIB,
                "argument_limit",
            )
            fn, _ = OPS[operation]
            session = Session(self, cancel or threading.Event())
            spec = inspect.signature(fn)
            bound = spec.bind(
                session,
                operation if operation in BASE else operation.split(".", 1)[1],
                **args,
            )
            for k, v in args.items():
                bound.arguments[k] = TypeAdapter(
                    spec.parameters[k].annotation
                ).validate_python(v, strict=True)
            result = fn(*bound.args, **bound.kwargs)
            session.tick()
            return self.present(
                dict(
                    complete=True,
                    errors=[],
                    limit_hit=False,
                    truncated=bool(operation in BASE and result.get("truncated")),
                    data=result,
                ),
                budget,
            )
        except Problem as e:
            return fail(str(e))
        except Exception as e:
            return fail(type(e).__name__)

    def batch(self, calls, parallel=False, cancel=None):
        if not 1 <= len(calls) <= 16 or any(
            set(c) - {"operation", "arguments"}
            or c.get("operation") not in self.names
            or c.get("operation") == "build.run"
            for c in calls
        ):
            return fail("invalid_batch")

        def one(c):
            if cancel and cancel.is_set():
                return fail("cancelled")
            return self.execute(c["operation"], c.get("arguments"), 2048, cancel)

        if parallel:
            with ThreadPoolExecutor(2) as pool:
                items = list(pool.map(one, calls))
        else:
            items = list(map(one, calls))
        return dict(
            complete=all(i["complete"] for i in items),
            items=items,
            errors=[e for i in items for e in i["errors"]],
            limit_hit=any(i["limit_hit"] for i in items),
        )

    def job(self, action, job_id="", calls=None):
        with self.lock:
            if action == "start":
                if not calls or len(calls) > 16 or len(encode(calls)) > MIB:
                    return fail("job_limit")
                if len(self.jobs) >= 16:
                    old = next(
                        (k for k, v in self.jobs.items() if v["future"].done()), None
                    )
                    if not old:
                        return fail("job_limit")
                    del self.jobs[old]
                job_id = secrets.token_hex(12)
                entry = self.jobs[job_id] = {"calls": calls, "items": []}
            elif job_id not in self.jobs:
                return fail("job_not_found")
            else:
                entry = self.jobs[job_id]
            if action == "cancel":
                entry["stop"].set()
            if action in ("start", "resume"):
                if action == "resume" and not entry["future"].done():
                    return fail("still_running")
                stop = entry["stop"] = threading.Event()

                def worker():
                    for c in entry["calls"][len(entry["items"]) :]:
                        if stop.is_set():
                            break
                        r = self.batch([c], cancel=stop)
                        if stop.is_set():
                            break
                        with self.lock:
                            entry["items"].append(r.get("items", [r])[0])

                entry["future"] = self.pool.submit(worker)
            elif action not in ("status", "cancel", "result"):
                return fail("bad_action")
            done = entry["future"].done()
            items = list(entry["items"])
            full = len(items) == len(entry["calls"])
            return dict(
                job_id=job_id,
                status="running" if not done else "finished" if full else "stopped",
                completed=len(items),
                total=len(entry["calls"]),
                complete=done and full and all(i["complete"] for i in items),
                items=items if action == "result" else [],
            )

    def install(self, app):
        from typing import Any

        hints = ToolAnnotations(
            readOnlyHint=True, destructiveHint=False, openWorldHint=False
        )

        @app.tool(annotations=hints)
        def capabilities() -> dict[str, Any]:
            """Enabled operations, optional permissions and limits."""
            return dict(
                version="0.3.0",
                operations=self.names,
                host_metrics=self.metrics,
                builds=sorted(self.builds),
                health=sorted(self.targets),
                video=bool(self.ffmpeg),
                cache=bool(self.state),
                max_jobs=16,
                workers=3,
                batch_limit=16,
            )

        @app.tool(annotations=hints)
        def discover(query: str = "") -> dict[str, Any]:
            """Find operations by module, name or description."""
            return {
                k: OPS[k][1]
                for k in self.names
                if query.lower() in (k + " " + OPS[k][1]).lower()
            }

        @app.tool(annotations=hints)
        def describe(operation: str) -> dict[str, Any]:
            """Inspect operation parameters before calling execute."""
            return (
                schema(operation)
                if operation in self.names
                else fail("unknown_operation")
            )

        @app.tool()
        async def execute(
            operation: str, arguments: dict[str, Any], budget: int = 12000
        ) -> dict[str, Any]:
            """Run one operation. Output may be paged. build.run is opt-in and may modify the workspace."""
            return await asyncio.get_running_loop().run_in_executor(
                self.pool, self.execute, operation, arguments, budget
            )

        @app.tool()
        async def batch(
            calls: list[dict[str, Any]], parallel: bool = False
        ) -> dict[str, Any]:
            """Up to 16 {operation,arguments} requests. No build.run."""
            return await asyncio.get_running_loop().run_in_executor(
                self.pool, self.batch, calls, parallel
            )

        @app.tool()
        def job(
            action: str, job_id: str = "", calls: list[dict[str, Any]] | None = None
        ) -> dict[str, Any]:
            """start, status, result, cancel, resume a session-local sequential batch at operation boundaries."""
            return self.job(action, job_id, calls)

        @app.tool(annotations=hints)
        def result(
            result_id: str, offset: int = 0, budget: int = 12000
        ) -> dict[str, Any]:
            """Fetch JSON text fragments with next_offset. Latest 16 oversized results only."""
            return self.page(result_id, offset, budget)
