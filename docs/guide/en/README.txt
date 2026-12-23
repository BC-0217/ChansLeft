ChansLeft · v0.3.0
https://github.com/BC-0217/ChansLeft/releases/tag/v0.3.0

ChansLeft is a local assistant for inspecting files, comparing builds and checking releases. It communicates with your AI client over standard input and output. It does not require an account or a hosted service.

Installation on Windows

Download the Windows ZIP from the release page and extract it. The executable is unsigned. Compare the SHA-256 hash of the downloaded ZIP with the value on the release page. Choose a dedicated folder containing only files that you trust and are willing to share with your AI client. Do not select a drive, your home folder or a folder containing secrets.

Connect to Codex

Replace both example paths with absolute paths on your computer. If the previous version is registered under the old name, remove that registration first. Run the registration command in PowerShell, then start a new session. Double-clicking the executable does not open a graphical user interface.

  # v0.1.x / v0.2.x → v0.3.0
  codex mcp remove chanleft

  # v0.3.0
  codex mcp add chansleft -- C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks
  codex mcp get chansleft

First checks

Ask your assistant to compare two build folders, find duplicate files or summarize a log. All file paths in requests must be relative to the folder you selected. Use forward slashes. The following command checks disk usage without an AI client.

  C:\Tools\ChansLeft\ChansLeft.exe --root D:\Checks --call disk.usage

Understanding results

An incomplete scan is not a successful verification. Check the error list and any limits reached. A completed scan can still report differences. Identical contents do not mean that a file is safe to delete. The cleanup report only suggests candidates.

  complete / errors / limit_hit / truncated

Optional features

File comparison, structured data, disk analysis, image inspection, log analysis, ZIP tools, build checks and server reports are available in one program. Running builds, sending network requests, collecting host metrics, decoding video and storing a persistent cache require additional configuration. Only enable trusted build profiles. A build can change files with your permissions.

  capabilities → discover → describe → execute
  batch / job / result

Uninstall

Remove the registration with the last command below. This does not delete your files. To update, close the client, replace the extracted program with the new release and restart the client.

  codex mcp remove chansleft
