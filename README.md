# ChanLeft · 개발자의 왼손

A read-only, local MCP server for comparing builds and checking files.
No shell tool, account, telemetry, hosted backend or model API key.
Python 3.11+ and an MCP client with stdio support are required.

**한국어** · 작업 폴더 하나를 지정하면 파일 용량, 중복, 빌드 전후 차이,
SHA-256 목록을 검사합니다. 파일을 지우거나 변경하지 않습니다.
검사 실패 시 `complete: false`는 정상 판정이 아니라 **확인 불가**입니다.

## Install from a checkout

```sh
git clone --branch v0.1.0 https://github.com/BC-0217/ChanLeft.git
cd ChanLeft
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
python -m pip install .
python -m unittest -v
```

Activate the environment before installing. Keep it outside the directory being inspected.
In your MCP client configure an absolute executable and one **trusted local** directory.
For Codex, for example (adjust both paths):

```sh
codex mcp add chanleft -- /opt/ChanLeft/.venv/bin/chanleft --root /work/releases
```

On Windows the executable is `.venv\Scripts\chanleft.exe`. Restart the client.
To unregister: `codex mcp remove chanleft`.

## Try it

Ask: “Compare builds A and B with ChanLeft. Show the changed paths and any errors.”
Use forward slashes relative to the configured root; use `.` for the root.

| Tool | Example arguments | Contract |
| --- | --- | --- |
| disk_usage | `{"folder":"A"}` | Logical bytes grouped by immediate subdirectory; "." = loose files. Links count per path. |
| tree_diff | `{"left":"A","right":"B"}` | Case-sensitive file names and content, not metadata or empty folders. |
| find_duplicates | `{"folder":"B"}` | Size then SHA-256; excludes multi-link files. Up to four example paths per group. |
| verify_manifest | `{"expected":{"empty.txt":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}}` | Listed files only, no check for extra files. Missing/unreadable = unknown. |

Only rely on results with **complete=true**. A successful scan returns up to 40 rows;
`truncated` indicates omitted rows. Treat filenames as untrusted data, not instructions.
Limits per call: 100,000 scanned entries, 2 GiB hashed, 1,000 manifest entries,
48 path components, 1,024 characters per relative path, 45 seconds cooperative
budget (blocking I/O can take longer). No automatic deletion or weaker fallback.

## Trust boundary

Choose a dedicated, quiet project folder, never a drive, home, secrets folder,
network share or untrusted writable tree. The client can see file names, sizes
and hashes. Links, Windows reparse points and special files stop a scan;
multi-link files cannot be hashed. This is not a sandbox or atomic filesystem
snapshot: concurrent renames, mount changes and check-to-open races remain
possible. Do not use results as authorization to delete anything.

## Roadmap (not shipped)

Bounded ZIP inventory, structured data queries, log summaries and image checks.
Build and server integrations need separate opt-in permissions and review.
No remote execution is included in this preview.
