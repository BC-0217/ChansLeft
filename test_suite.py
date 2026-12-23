"""Offline scenario coverage for every discovered operation."""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from leftkit.engine import OPS, Engine, schema


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


class Suite(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        r = self.r = base / "root"
        r.mkdir()
        for d in ("a", "b"):
            (r / d).mkdir()
            (r / d / "x").write_bytes(b"abc")
        (r / "data.json").write_text('[{"x":2,"k":"u"},{"x":2,"k":"v"}]')
        (r / "report.json").write_text(
            '{"cpu_percent":30,"memory_percent":92,"disk_percent":10}'
        )
        (r / "tests.xml").write_text(
            '<testsuite><testcase name="red"><failure/></testcase></testsuite>'
        )
        (r / "log.txt").write_text(
            "2026-01-01 12:00 ERROR: bad\nWARN retry\npassword=fixture\nWARN retry\n"
        )
        with zipfile.ZipFile(r / "a.zip", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("x", "abc")
            z.writestr("demo.dist-info/METADATA", "Name: demo\nVersion: 1\n")
        Image.new("RGB", (8, 8), "red").save(r / "a.png")
        Image.new("RGB", (8, 8), "blue").save(r / "b.png")
        self.e = Engine(r, state=str(base / "cache.sqlite"))
        self.addCleanup(self.e.state.close)
        self.addCleanup(self.e.db.close)
        self.addCleanup(self.e.pool.shutdown)
        self.video = os.environ.get("CHANSLEFT_TEST_FFMPEG") or shutil.which("ffmpeg")

    def ok(self, key, **kwargs):
        r = self.e.execute(key, kwargs, 64000)
        self.assertTrue(r["complete"], (key, r))
        return r["data"]

    def test_operations(self):
        listener = HTTPServer(("127.0.0.1", 0), Health)
        self.addCleanup(listener.server_close)
        threading.Thread(target=listener.serve_forever, daemon=True).start()
        self.addCleanup(listener.shutdown)
        policy = self.r.parent / "profiles.toml"
        policy.write_text(
            "[build]\ncheck = "
            + json.dumps([sys.executable, "-I", "-c", "pass"])
            + '\n[health]\nloop = "http://127.0.0.1:'
            + str(listener.server_port)
            + '/health"\nsecure="https://example.invalid/"'
        )
        from leftkit.operations import load_policy

        e = self.e
        e.builds, e.targets = load_policy(policy)
        e.metrics = True
        if self.video:
            e.ffmpeg = self.video
            subprocess.run(
                [
                    self.video,
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=blue:size=32x32:duration=1",
                    "-c:v",
                    "mpeg4",
                    "-movflags",
                    "+faststart",
                    str(self.r / "tiny.mp4"),
                ],
                check=True,
                timeout=12,
            )
        cases = {}
        for k in OPS:
            group, op = k.split(".")
            a = {}
            if group == "file":
                if op in (
                    "hash_files",
                    "stat",
                    "compare_files",
                    "common_prefix",
                    "text_diff",
                ):
                    a = dict(paths=["a/x", "b/x"])
                elif op == "glob":
                    a = dict(pattern="a/*")
                elif op == "verify_absence":
                    a = dict(paths=["not-there"])
                elif op == "verify_copy":
                    a = dict(source="a", destination="b")
                elif op == "tree_diff":
                    a = dict(left="a", right="b")
                elif op == "verify_manifest":
                    a = dict(expected={"a/x": hashlib.sha256(b"abc").hexdigest()})
            if group == "disk" and op in ("growth", "diff_snapshots"):
                a = dict(before={}, after={"x": {"bytes": 20}})
            if group == "data":
                a = dict(
                    path="data.json",
                    column="x",
                    columns=["x"],
                    where={"x": 2},
                    required=["x"],
                )
                if op == "compare":
                    a = dict(left="data.json", right="data.json")
                if op == "detect_encoding":
                    a = dict(path="data.json")
            if group == "log":
                a = dict(path="log.txt", needle="retry")
            if group == "archive":
                a = dict(path="a.zip", member="x", needle="x")
                if op == "compare":
                    a = dict(left="a.zip", right="a.zip")
                if op == "pack":
                    a = dict(paths=["a/x"])
                if op == "extract":
                    a = dict(path="a.zip", member="x")
            if group == "image":
                a = dict(path="a.png", box=[0, 0, 4, 4])
                if op in ("compare", "diff", "similarity"):
                    a = dict(left="a.png", right="b.png")
                if op in ("contact_sheet", "find_similar"):
                    a = dict(paths=["a.png", "b.png"])
                if op == "extract_frame":
                    a = dict(path="tiny.mp4")
            if group == "build":
                if op == "run":
                    a = dict(profile="check")
                elif op in ("compiler_errors", "wheel_metadata", "junit"):
                    a = dict(
                        path={
                            "compiler_errors": "log.txt",
                            "junit": "tests.xml",
                            "wheel_metadata": "a.zip",
                        }[op]
                    )
                elif op != "profiles":
                    a = dict(sources=["a/x"], required=["a/x"], max_bytes=2000000)
            if group == "server":
                if op in ("report", "thresholds"):
                    a = dict(path="report.json")
                if op in ("health", "latency"):
                    a = dict(profile="loop")
                if op == "tls_expiry":
                    a = dict(profile="secure")
            with self.subTest(key=k):
                self.assertEqual(schema(k)["operation"], k)
                if k == "server.tls_expiry":
                    with patch("http.client.HTTPSConnection") as cls:
                        cls.return_value.sock.getpeercert.return_value = {
                            "notAfter": "Dec 31 23:59:59 2035 GMT"
                        }
                        cases[k] = self.ok(k, **a)
                elif k == "image.extract_frame" and not self.video:
                    self.assertFalse(e.execute(k, a)["complete"])
                    cases[k] = None
                else:
                    cases[k] = self.ok(k, **a)
        self.assertEqual(len(cases), len(OPS))
        self.assertEqual(cases["server.health"]["status"], 204)
        self.assertEqual(cases["build.junit"]["failed"], ["red"])
        self.assertTrue(cases["build.run"]["success"])
        self.assertTrue(cases["file.verify_copy"]["verified"])
        self.assertEqual(cases["file.verify_manifest"]["status"], "verified")
        self.assertEqual(cases["disk.growth"][0]["delta"], 20)
        self.assertEqual(cases["file.tree_diff"]["status"], "identical")
        self.assertTrue(cases["file.verify_absence"]["absent"])
        self.assertEqual(cases["image.compare"]["changed_pixels"], 64)
        self.assertEqual(cases["data.aggregate"]["sum"], 4)
        self.assertEqual(cases["archive.read_text"], "abc")
        self.assertEqual(base64.b64decode(cases["archive.extract"]["base64"]), b"abc")
        self.assertNotIn("fixture", str(cases["log.redact"]))
        self.assertGreater(self.ok("file.incremental_manifest")["hits"], 0)
        (self.r / "a/x").write_bytes(b"abcd")
        self.assertEqual(
            self.ok("file.incremental_manifest")["manifest"]["a/x"],
            hashlib.sha256(b"abcd").hexdigest(),
        )
        self.assertFalse(
            self.ok("file.verify_copy", source="a", destination="b")["verified"]
        )

    def test_denials(self):
        for k, a in [
            ("server.health", {"profile": "https://bad.invalid"}),
            ("server.summary", {}),
            ("build.run", {"profile": "whoami"}),
            ("data.query", {"path": "../file"}),
            ("image.extract_frame", {"path": "x"}),
            ("file.hash_files", {"paths": "abc"}),
            ("archive.pack", {"paths": ["../no"]}),
            ("file.stat", {"paths": ["/etc"]}),
            ("disk.snapshot", {"unexpected": True}),
            ("no.such", {}),
        ]:
            self.assertFalse(self.e.execute(k, a)["complete"], k)
        self.assertFalse(self.e.batch([{"operation": "build.run"}])["complete"])
        with zipfile.ZipFile(self.r / "evil.zip", "w") as z:
            z.writestr("../x", "data")
        self.assertFalse(
            self.e.execute("archive.list", {"path": "evil.zip"})["complete"]
        )
        (self.r / "bad.yaml").write_text("a: &a 1\nb: *a")
        self.assertFalse(self.e.execute("data.count", {"path": "bad.yaml"})["complete"])
        (self.r / "bad.json").write_text('{"a":1,"a":2}')
        self.assertFalse(self.e.execute("data.count", {"path": "bad.json"})["complete"])

    def test_large_zip(self):
        path = self.r / "bundle.zip"
        block = b"x" * (1024**2)
        for mb in (23, 33):
            digest = hashlib.sha256()
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                with z.open("app.exe", "w") as stream:
                    for _ in range(mb):
                        stream.write(block)
                        digest.update(block)
            if mb == 23:
                self.assertTrue(self.ok("archive.verify", path=path.name)["crc_ok"])
                self.assertEqual(
                    self.ok("archive.hashes", path=path.name)["app.exe"],
                    digest.hexdigest(),
                )
                self.assertFalse(
                    self.e.execute(
                        "archive.extract", dict(path=path.name, member="app.exe")
                    )["complete"]
                )
            else:
                self.assertEqual(
                    self.e.execute("archive.verify", dict(path=path.name))["errors"],
                    ["expanded_limit"],
                )

    def test_formats(self):
        for ext, body in {
            "csv": "name\nchan\n",
            "tsv": "name\nchan\n",
            "jsonl": '{"name":"chan"}',
            "xml": "<r><e><name>chan</name></e></r>",
            "yaml": "- name: chan",
        }.items():
            p = self.r / ("a." + ext)
            p.write_text(body)
            self.assertEqual(self.ok("data.query", path=p.name), [{"name": "chan"}])

    def test_runtime(self):
        e = self.e
        r = e.execute("file.list", {}, 256)
        chunks = []
        while True:
            chunks.append(r["json_fragment"])
            if r["next_offset"] is None:
                break
            r = e.page(r["result_id"], r["next_offset"], 256)
        self.assertEqual(json.loads("".join(chunks))["data"], self.ok("file.list"))
        calls = [
            {"operation": "disk.usage"},
            {"operation": "file.hash_files", "arguments": {"paths": ["a/x"]}},
        ]
        self.assertTrue(e.batch(calls, True)["complete"])
        j = e.job("start", calls=calls)["job_id"]
        e.jobs[j]["future"].result(4)
        self.assertTrue(e.job("result", j)["complete"])
        with patch.object(
            e, "batch", side_effect=lambda *a, **kw: (kw["cancel"].wait(1), {})[1]
        ):
            j = e.job("start", calls=calls)["job_id"]
            e.job("cancel", j)
            e.jobs[j]["future"].result(4)
            self.assertFalse(e.job("result", j)["complete"])
        e.job("resume", j)
        e.jobs[j]["future"].result(4)
        self.assertEqual(e.job("result", j)["completed"], 2)
