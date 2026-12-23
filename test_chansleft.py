import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import chansleft as c


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for folder in ("A", "B"):
            (self.root / folder).mkdir()
            (self.root / folder / "한글.txt").write_bytes(b"abc")

    def test_paths(self):
        for path in (
            "../other",
            "/etc",
            "x:y",
            "C:/dir",
            "nul",
            "x/../y",
            "file.",
            "file ",
            "\\\\host\\share",
            "a//b",
            "x" * 1025,
        ):
            with self.subTest(path=path), self.assertRaises(c.Problem):
                c.parts(path)
        with self.assertRaises(c.Problem):
            c.root_path(".")

    def test_links(self):
        link = self.root / "link"
        try:
            link.symlink_to(self.root.parent, target_is_directory=True)
        except OSError:
            self.skipTest("symlink unavailable")
        self.assertFalse(c.run(self.root, lambda s: s.tree("."))["complete"])

    def test_limits(self):
        for constant in ("MAX_FILES", "MAX_BYTES", "SECONDS"):
            with patch.object(c, constant, 0):
                result = c.run(
                    self.root,
                    lambda s: dict(digest=s.digest(*s.tree("A")[:1], "한글.txt")),
                )
                self.assertTrue(result["limit_hit"])
                self.assertEqual(result["status"], "unknown")

    def test_unstable(self):
        base, files = c.Scan(self.root).tree("A")
        (base / "한글.txt").write_bytes(b"changed")
        with self.assertRaisesRegex(c.Problem, "unstable"):
            c.Scan(self.root).digest(base, "한글.txt", files["한글.txt"])

    def test_hardlink(self):
        os.link(self.root / "A/한글.txt", self.root / "linked")
        with self.assertRaisesRegex(c.Problem, "hardlink"):
            c.Scan(self.root).digest(self.root, "linked")

    def test_stdio(self):
        import asyncio

        asyncio.run(self.check_tools())

    async def check_tools(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-I", "-m", "chansleft", "--root", str(self.root)],
        )
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            await client.initialize()
            tools = (await client.list_tools()).tools
            self.assertEqual(len(tools), 11)
            self.assertTrue(
                all(
                    t.annotations.readOnlyHint
                    for t in tools
                    if t.name
                    in {"disk_usage", "tree_diff", "verify_manifest", "find_duplicates"}
                )
            )

            async def call(tool, **args):
                reply = await client.call_tool(tool, args)
                self.assertFalse(reply.isError, reply.content)
                return reply.structuredContent

            def snapshot():
                return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

            baseline = snapshot()
            self.assertGreaterEqual(
                len((await call("capabilities"))["operations"]), 100
            )
            self.assertEqual((await call("disk_usage"))["logical_bytes"], 6)
            self.assertEqual((await call("find_duplicates"))["count"], 1)
            diff = dict(left="A", right="B")
            self.assertEqual((await call("tree_diff", **diff))["status"], "identical")
            h = hashlib.sha256(b"abc").hexdigest()
            for expected, status in [
                ({"A/한글.txt": h}, "verified"),
                ({"A/한글.txt": "0" * 64}, "mismatch"),
                ({"missing": h}, "unknown"),
                ({"../secret": h}, "unknown"),
                ({"A/한글.txt": h, "a/한글.txt": h}, "unknown"),
            ]:
                r = await call("verify_manifest", expected=expected)
                self.assertEqual(r["status"], status)
                self.assertEqual(r["complete"], status != "unknown")
            self.assertEqual(snapshot(), baseline)
            (self.root / "B/한글.txt").write_bytes(b"xyz")
            (self.root / "A/extra").touch()
            self.assertEqual((await call("tree_diff", **diff))["count"], 2)
