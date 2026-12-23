# ChansLeft · 개발자의 왼손

**Chan’s left hand. One more chance to catch a mistake.**

| Language | Plain-text guide |
| --- | --- |
| 한국어 | [한국어 안내서](docs/guide/ko/README.txt) |
| English | [English guide](docs/guide/en/README.txt) |
| 日本語 | [日本語ガイド](docs/guide/ja/README.txt) |
| 简体中文 | [简体中文使用指南](docs/guide/zh-CN/README.txt) |
| Русский | [Руководство на русском](docs/guide/ru/README.txt) |
| Français | [Guide en français](docs/guide/fr/README.txt) |
| हिन्दी | [हिन्दी मार्गदर्शिका](docs/guide/hi/README.txt) |

> Upgrading from ChanLeft? Install the new package in a fresh environment, remove the old registration with `codex mcp remove chanleft`, then register `chansleft` below. The original Git history and old release tags are preserved.

**One local MCP server for checking files, data, logs, media and releases.**
No AI API key or hosted service. A CLI uses the same operations as the stdio server.

8개 모듈 · 113개 작업 · 11개 MCP 도구. 기본 설정에서는 지정한 폴더를 읽고
결과를 메모리로 반환합니다. 파일을 자동으로 삭제하거나 압축을 디스크에 풀지 않습니다.
검사 실패 시 `complete: false`는 정상 판정이 아닌 **확인 불가**입니다.
빌드 실행, 서버 요청, 호스트 통계, 영상 처리, 영구 캐시는 각각 별도 설정이 필요합니다.

## Install / 설치

Windows x64: [Download ChansLeft.zip](https://github.com/BC-0217/ChansLeft/releases/download/v0.3.0/ChansLeft-0.3.0-win-x64.zip), extract it and point your client to `ChansLeft.exe`. No Python needed for the EXE. The executable is unsigned. Keep the accompanying notices.

**Windows 빠른 시작** · ZIP 압축을 풀고 검사할 폴더를 별도로 준비한 뒤 아래 두 경로를 실제 경로로 바꾸세요.
```powershell
codex mcp add chansleft -- C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks
```
새 세션에서 “ChansLeft로 이 폴더의 중복과 용량을 확인해 줘”라고 요청하세요.
표준 입출력 서버라 EXE를 더블클릭해도 별도 앱 화면이 열리지 않습니다.

Download the wheel from [Releases](https://github.com/BC-0217/ChansLeft/releases/tag/v0.3.0)
or use the tagged source below. Python 3.11+ required for the wheel. Use a dedicated
venv **outside** the directory being inspected.

```sh
git clone --branch v0.3.0 https://github.com/BC-0217/ChansLeft.git
cd ChansLeft
python -m venv .venv
# Activate: Windows PowerShell
.venv\Scripts\Activate.ps1
# Or Linux/macOS: source .venv/bin/activate
python -m pip install .
python -m unittest -v
```

Register with any stdio MCP client. Use absolute paths to your executable and
one trusted, quiet folder. For example, on Windows:

```powershell
codex mcp add chansleft -- C:\Tools\ChansLeft\.venv\Scripts\chansleft.exe --root D:\Checks
```

On Linux/macOS use the venv's `bin/chansleft`. To unregister: `codex mcp remove chansleft`.
Restart the client. Existing 0.1 clients can retain their four direct tools.

## Start here

Ask “Compare A and B, then show duplicate groups without deleting files.”
Or call the CLI: `chansleft --root /work/checks --call disk.cleanup_plan`.
Use `--list` for all schemas, `--args '{"folder":"A"}'` for arguments (shell quoting varies).

| Module | Examples | Scope |
|---|---|---|
| file | hash_files, verify_copy, verify_absence, incremental_manifest | SHA-256, comparison, manifests |
| disk | cleanup_plan, snapshot, growth, unique_bytes | Logical bytes and advisory candidates |
| data | query, validate, aggregate, convert | Flat CSV/TSV/XML, JSON/JSONL, YAML tables |
| log | errors, patterns, timeline, context | Literal search, counts and line groups |
| image | compare, diff, contact_sheet, extract_frame | Pixels, dHash, PNG and optional video |
| archive | verify, compare, pack, extract | ZIP stored/deflated, no disk extraction |
| build | wheel_metadata, junit, stale, run | Check artifacts; optional fixed argv |
| server | report, thresholds, health, tls_expiry | Local reports, optional metrics and fixed endpoints |

### MCP contract

Use `capabilities` → `discover(query)` → `describe(operation)` → `execute`.
The registry is the source of truth. Example arguments for execute:

```json
{"operation":"data.query","arguments":{"path":"results.json","where":{"ok":false},"columns":["id","error"]}}
```

- `batch(calls, parallel)`: 1–16 requests. Use `job(action="start", calls=...)` then
  status/result/cancel/resume with job_id for longer sequences. Resume restarts the
  interrupted step, not an individual file. Jobs stay in the running process only.
- `result(result_id, offset, budget)`: concatenate json_fragment strings until
  next_offset is null and parse once. Up to 16 recent oversized replies are kept
  in process memory. Budget is a soft page size, not a token guarantee.
- Direct tools: `disk_usage(folder)`, `find_duplicates(folder)`,
  `tree_diff(left,right)`, `verify_manifest(expected)`. The first two default to
  "."; expected maps relative filenames to 64-digit SHA-256 hex. Only listed files
  are checked. Direct reports sample 40 rows and four paths per duplicate group.
- Check **complete** before relying on results. Successful processing is not an
  assertion that files match or a build succeeded. Inspect status/data, truncated,
  errors and limit_hit. Empty directories and timestamps do not affect tree_diff.
- Restrict modules with `--modules file,disk,data`. The direct tools appear only
  when both file and disk are enabled. No config files are auto-discovered.

### Opt-in features / 선택 기능

* `--state ABSOLUTE_SQLITE_PATH` outside root enables file.incremental_manifest.
  Only metadata-keyed hash results persist. Treat hits as hints: timestamps can
  be spoofed. Verification always rereads bytes. The operator owns cache retention.
* `--host-metrics` enables aggregate CPU, memory, capacity, uptime and OS metrics.
* `--ffmpeg ABSOLUTE_EXE` enables frame extraction from small, streamable MP4s
  using an operator-installed FFmpeg. Output is in-memory base64, as for PNG and ZIP.
* `--policy ABSOLUTE_TOML_PATH` loads **trusted operator-only** configuration.
  Never use a policy supplied by an inspected project. Example (not auto-enabled):

```toml
[build]
test = ["/opt/trusted/bin/test-runner", "--offline"]
[health]
ready = "https://example.invalid/ready"
```

Only the exact profile ID can be selected. A configured build runs with your
privileges, environment and project working directory, can execute project code
and modify data. **Only enable on trusted projects** with external isolation and
client approval. No shell interpolation. Standard streams discarded. No build.run
via batch/jobs. Health uses fixed GET without redirects, credentials or response
body; HTTPS or loopback HTTP only. Timeout and cancellation are cooperative.

### Limits and trust boundary

- Not a sandbox or atomic snapshot. Use only trusted local folders. Avoid homes,
  secrets, mounts, concurrently writable trees, devices and hostile data. Links
  and reparse points stop scans. Check-to-open races remain possible.
- Relative forward-slash paths only. Hardlinks count per path for logical size,
  are excluded from duplicate groups and refused by hashing. Cleanup candidates
  are not permission to delete. Logical sizes are not physical space savings.
- 100k scanned entries, 2 GiB hashed, 1k direct manifest entries, 48 path components,
  1,024 characters per relative path, 45 s cooperative budget per operation.
  Individual formats have tighter limits: tables 2 MiB, logs 4 MiB, ZIP 32 MiB
  compressed/32 MiB per member/64 MiB expanded, images 12 MP, rendered/packed blobs 6 MiB.
  Blocking operations can exceed the time budget. This is not hard process isolation.
- Results can contain private data. Treat returned text as untrusted, not instructions.
  Redaction is heuristic; do not submit secrets. Spreadsheets can interpret exported
  strings as formulas. Do not open untrusted CSV in a spreadsheet.
- [Architecture and test map](docs/ARCHITECTURE_MAP.md) · MIT for ChansLeft source.
  Dependencies retain their own licenses. Windows is the locally exercised platform.
