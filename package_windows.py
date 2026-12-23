"""Bundle the tested onefile binary with notices from an isolated build venv."""

import importlib.metadata
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __name__ == "__main__":
    assert sys.prefix != sys.base_prefix and sys.platform == "win32"
    root = Path("dist")
    dest = root / "ChansLeft-0.3.0-win-x64.zip"
    with ZipFile(dest, "w", ZIP_DEFLATED) as z:
        z.write(root / "ChansLeft-win-x64.exe", "ChansLeft.exe")
        z.write("README.md")
        z.write("LICENSE")
        for guide in sorted(Path("docs/guide").glob("*/README.txt")):
            z.write(guide)
        z.write(Path(sys.base_prefix) / "LICENSE.txt", "notices/Python.txt")
        for d in importlib.metadata.distributions():
            if d.name.lower() in {"chansleft", "imageio-ffmpeg", "pip", "ruff"}:
                continue
            for f in d.files or []:
                if not any(
                    token in f.name.lower()
                    for token in ("license", "copying", "notice")
                ):
                    continue
                if f.suffix.lower() not in (
                    "",
                    ".txt",
                    ".md",
                    ".rst",
                    ".apache",
                    ".bsd",
                    ".apachel",
                    ".mit",
                ):
                    continue
                file = Path(d.locate_file(f)).resolve()
                assert file.is_relative_to(Path(sys.prefix).resolve())
                z.write(
                    file,
                    "notices/"
                    + d.name
                    + "-"
                    + d.version
                    + "/"
                    + file.relative_to(Path(sys.prefix).resolve()).as_posix(),
                )
    with ZipFile(dest) as z:
        assert z.testzip() is None
        print(dest, len(z.namelist()))
