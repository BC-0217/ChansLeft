"""Exercise the installed wheel, or set CHANSLEFT_EXE for a standalone build."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class Wire(unittest.IsolatedAsyncioTestCase):
    async def test_gateway(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "sample.json").write_text('[{"n":4},{"n":8}]')
            (root / "large.log").write_text("WARN hello\n" * 100)
            exe = os.getenv("CHANSLEFT_EXE")
            args = [] if exe else ["-I", "-m", "chansleft"]
            spec = StdioServerParameters(
                command=exe or sys.executable, args=args + ["--root", str(root)]
            )
            async with stdio_client(spec) as streams, ClientSession(*streams) as client:
                await client.initialize()

                async def call(name, **params):
                    r = await client.call_tool(name, params)
                    self.assertFalse(r.isError, r.content)
                    self.assertIsInstance(r.structuredContent, dict)
                    return r.structuredContent

                ops = (await call("capabilities"))["operations"]
                self.assertEqual(len(ops), 113)
                self.assertEqual(set(await call("discover")), set(ops))
                for op in ops:
                    self.assertEqual(
                        (await call("describe", operation=op))["operation"], op
                    )
                a = dict(
                    operation="data.aggregate",
                    arguments=dict(path="sample.json", column="n"),
                )
                self.assertEqual((await call("execute", **a))["data"]["sum"], 12)
                self.assertFalse(
                    (
                        await call(
                            "execute", operation="build.run", arguments={"profile": "x"}
                        )
                    )["complete"]
                )
                self.assertTrue(
                    (await call("batch", calls=[a, a], parallel=True))["complete"]
                )
                started = await call("job", action="start", calls=[a])
                for _ in range(100):
                    end = await call("job", action="result", job_id=started["job_id"])
                    if end["complete"]:
                        break
                    await asyncio.sleep(0.02)
                self.assertEqual(end["items"][0]["data"]["mean"], 6)
                page = await call(
                    "execute",
                    operation="log.warnings",
                    arguments={"path": "large.log"},
                    budget=256,
                )
                chunks = []
                while True:
                    chunks.append(page["json_fragment"])
                    if page["next_offset"] is None:
                        break
                    page = await call(
                        "result",
                        result_id=page["result_id"],
                        offset=page["next_offset"],
                    )
                self.assertEqual(len(json.loads("".join(chunks))["data"]), 100)
