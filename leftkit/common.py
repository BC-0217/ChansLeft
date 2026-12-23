import json
import os

from chansleft import Scan, check, regular, stamp

OPS = {}
MIB = 1024**2


def ops(group, names, help_text):
    def register(fn):
        for name in names.split():
            key = group + "." + name
            assert key not in OPS
            OPS[key] = (fn, help_text)
        return fn

    return register


def encode(data):
    return json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def fail(code):
    return dict(
        complete=False,
        status="unknown",
        errors=[code],
        limit_hit=code.endswith("_limit"),
        truncated=True,
    )


def text(data, encoding="utf-8-sig"):
    check(encoding in {"utf-8-sig", "utf-8", "utf-16", "cp949", "latin-1", "ascii"})
    return data.decode(encoding)


def unique(pairs):
    d = {}
    for k, v in pairs:
        check(k not in d, "duplicate_key")
        d[k] = v
    return d


class Session(Scan):
    def __init__(self, engine, cancel):
        super().__init__(engine.root)
        self.engine = engine
        self.cancel = cancel
        self.read_bytes = 0

    def tick(self):
        check(not self.cancel.is_set(), "cancelled")
        super().tick()

    def read(self, path, cap=8 * MIB):
        self.tick()
        p = self.locate(self.root, path)
        s = regular(p)
        check(s.st_nlink == 1, "hardlink")
        check(
            s.st_size <= cap and self.read_bytes + s.st_size <= 128 * MIB, "input_limit"
        )
        with p.open("rb") as f:
            check(stamp(s) == stamp(os.fstat(f.fileno())), "unstable")
            data = f.read(cap + 1)
            check(stamp(s) == stamp(os.fstat(f.fileno())), "unstable")
        check(len(data) == s.st_size and stamp(regular(p)) == stamp(s), "unstable")
        self.read_bytes += len(data)
        return data

    def files(self, folder):
        base, found = self.tree(folder)
        return base, dict(sorted(found.items()))
