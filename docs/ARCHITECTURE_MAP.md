# ChansLeft architecture · 0.3.0

| Stable ID | Owner / boundary | Flow | Invariant | Regression |
|---|---|---|---|---|
| CL01 | chansleft.main / server | CLI or SDK stdio → CL02, four direct wrappers → CL03 | explicit local root; stdout reserved | Tests.test_stdio, Wire.test_gateway |
| CL02 | leftkit.engine.Engine | discover/describe → bind strict args → execute → bounded result or SQLite page | full ID only for BASE; other handlers receive local verb | Suite.test_operations |
| CL03 | chansleft.Scan, leftkit.common.Session | path → lstat → stable read or SHA-256 | fail closed on access, links, mutation or limits | Tests.test_paths, test_unstable, test_hardlink, test_limits |
| CL04 | leftkit.files | CL03 → file/disk reports; optional metadata digest DB | no deletion; never reuse cache to verify | Suite.test_operations |
| CL05 | leftkit.data | CL03 → table/log parsing | flat tables, no YAML aliases or XML DTD; do not trust redaction | Suite.test_formats, test_denials |
| CL06 | leftkit.media | CL03 → ZIP/Pillow → base64; explicit FFmpeg process | streamed verification, no archive filesystem extraction | Suite.test_operations, test_large_zip, test_denials |
| CL07 | leftkit.operations | CL03 → reports; policy → fixed argv or GET | no MCP-supplied command or address | Suite.test_denials, test_operations |
| CL08 | Engine.job/batch/page | queued → running → stopped/finished → resume pending step | 16 jobs, no build.run via job/batch, process-local state | Suite.test_runtime, Wire.test_gateway |
| CL09 | standalone.main | bootloader → duplicate stdio descriptors → CL01 → restore | SDK cleanup must not close bootloader stdout | Wire.test_gateway with CHANSLEFT_EXE |

Dependency direction: CL01 lazily imports CL02. CL02 imports CL04–07 to register operations.
CL04–07 read via CL03; CL06 and CL07 have explicit optional process boundaries.
Direct compatibility callbacks do not execute policy profiles. CL08 uses an in-memory
SQLite page table and an optional out-of-root SQLite file for advisory hashes only.

## Reproduce

Install the wheel into an isolated Python 3.11 environment first. Run
`python -m unittest -v` from this checkout. Set CHANSLEFT_TEST_FFMPEG to an
absolute FFmpeg path for real video generation/decoding; otherwise that case
checks disabled behavior. Local HTTP uses a loopback fixture; certificate
expiry uses a mocked TLS socket. No production endpoints are required.

Optional local Windows build: install PyInstaller in the build environment, then
`python -m PyInstaller --onefile --name ChansLeft-win-x64 --copy-metadata mcp --exclude-module imageio_ffmpeg --exclude-module pytest --exclude-module tkinter standalone.py`.
Set CHANSLEFT_EXE to the resulting absolute filename and run `python -m unittest -v test_wire`.
The wheel is the portable distribution; FFmpeg is not bundled.

The implementation is Python, not a Rust rewrite. Blocking I/O can overrun
deadlines. Job resume is per operation, not after process restart. Tests are
evidence for fixtures, not proof of universal correctness.
