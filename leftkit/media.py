import base64
import hashlib
import io
import itertools
import struct
import subprocess
import zipfile
from collections import Counter
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, ImageStat

from chansleft import check, parts

from .common import MIB, ops, text


def payload(data, kind):
    check(len(data) <= 6 * MIB, "output_limit")
    return dict(
        media_type=kind,
        sha256=hashlib.sha256(data).hexdigest(),
        base64=base64.b64encode(data).decode(),
    )


def zip_index(s, path):
    raw = s.read(path, 32 * MIB)
    pos = raw.rfind(b"PK\x05\x06")
    check(pos >= 0 and pos + 22 <= len(raw), "bad_zip")
    disk, start, count, total, size, offset, comment = struct.unpack_from(
        "<4H2LH", raw, pos + 4
    )
    check(
        not disk
        and not start
        and count == total
        and total <= 4096
        and size <= 2 * MIB
        and pos + 22 + comment == len(raw)
        and offset + size == pos,
        "zip_limit",
    )
    check(raw[offset:pos].count(b"PK\x01\x02") == total, "bad_directory")
    z = zipfile.ZipFile(io.BytesIO(raw))
    files = {}
    seen = set()
    expanded = 0
    check(len(z.infolist()) == total, "entry_limit")
    for item in z.infolist():
        name = item.orig_filename
        check(
            name == item.filename and not name.startswith("/") and "\\" not in name,
            "unsafe_member",
        )
        key = name.removesuffix("/")
        parts(key)
        check(key.casefold() not in seen, "collision")
        seen.add(key.casefold())
        check(
            not item.flag_bits & 1
            and item.compress_type in (0, 8)
            and (item.external_attr >> 28) in (0, 4, 8),
            "unsupported_member",
        )
        expanded += item.file_size
        check(expanded <= 64 * MIB and item.file_size <= 32 * MIB, "expanded_limit")
        if not item.is_dir():
            files[name] = item
    return z, files


@ops(
    "archive",
    "list summary verify hashes largest extensions search read_text",
    "Inspect bounded ZIP (stored/deflate). Verify reads CRCs; search member names by literal; read_text needs member.",
)
def zip_query(s, op, path: str, member: str = "", needle: str = ""):
    z, files = zip_index(s, path)
    with z:
        if op == "summary":
            return dict(
                files=len(files),
                bytes=sum(f.file_size for f in files.values()),
                compressed=sum(f.compress_size for f in files.values()),
            )
        if op == "extensions":
            return Counter(Path(n).suffix for n in files)
        if op == "search":
            return [n for n in files if needle.casefold() in n.casefold()]
        if op == "read_text":
            check(files[member].file_size <= MIB, "text_limit")
            return text(z.read(member))
        if op in ("verify", "hashes"):
            hashes = {}
            for n in files:
                s.tick()
                digest = hashlib.sha256()
                size = 0
                with z.open(n) as stream:
                    while block := stream.read(MIB):
                        s.tick()
                        size += len(block)
                        check(size <= files[n].file_size, "expanded_limit")
                        digest.update(block)
                check(size == files[n].file_size, "member_length")
                hashes[n] = digest.hexdigest()
            return hashes if op == "hashes" else dict(crc_ok=True, files=len(files))
        rows = [
            dict(path=n, bytes=f.file_size, crc32=f"{f.CRC:08x}")
            for n, f in files.items()
        ]
        return rows if op == "list" else sorted(rows, key=lambda r: -r["bytes"])[:20]


@ops("archive", "compare", "Compare ZIP member names and decompressed SHA-256 hashes.")
def zip_compare(s, op, left: str, right: str):
    a, b = [zip_query(s, "hashes", p) for p in (left, right)]
    return [n for n in sorted(a.keys() | b.keys()) if a.get(n) != b.get(n)]


@ops(
    "archive",
    "pack",
    "Create a ZIP in memory; returns base64, never writes to a workspace.",
)
def pack(s, op, paths: list[str]):
    check(
        0 < len(paths) <= 512 and len(set(p.casefold() for p in paths)) == len(paths),
        "paths_limit",
    )
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for p in paths:
            z.writestr(p, s.read(p, 4 * MIB))
            check(b.tell() <= 6 * MIB and s.read_bytes <= 32 * MIB, "output_limit")
    return payload(b.getvalue(), "application/zip")


def image(s, path):
    with Image.open(
        io.BytesIO(s.read(path, 16 * MIB)),
        formats=("PNG", "JPEG", "WEBP", "BMP", "GIF"),
    ) as im:
        check(im.width * im.height <= 12_000_000, "pixel_limit")
        return im.format, ImageOps.exif_transpose(im).convert("RGBA")


def png(im):
    b = io.BytesIO()
    im.save(b, format="PNG")
    return payload(b.getvalue(), "image/png")


def dhash(im):
    x = list(im.convert("L").resize((9, 8)).tobytes())
    return sum(
        (x[j] > x[j + 1]) << i for i, j in enumerate(k for k in range(72) if k % 9 != 8)
    )


@ops(
    "image",
    "info blank clipping palette transparency dhash thumbnail grayscale crop",
    "First frame of local images. edge contact is a clipping heuristic. Rendered PNGs returned in memory.",
)
def one(s, op, path: str, size: int = 256, box: list[int] | None = None):
    fmt, im = image(s, path)
    alpha = im.getchannel("A")
    bounds = alpha.getbbox()
    if op == "info":
        return dict(format=fmt, width=im.width, height=im.height, visible_box=bounds)
    if op == "blank":
        return dict(
            transparent=not bounds, uniform=all(a == b for a, b in im.getextrema())
        )
    if op == "clipping":
        return dict(
            touches_edge=bool(
                bounds
                and (0 in bounds[:2] or bounds[2] == im.width or bounds[3] == im.height)
            )
        )
    if op == "transparency":
        return dict(
            transparent_pixels=alpha.histogram()[0], opaque_pixels=alpha.histogram()[-1]
        )
    if op == "dhash":
        return f"{dhash(im):016x}"
    if op == "palette":
        im.thumbnail((128, 128))
        return sorted(im.getcolors(16384), reverse=True)[:8]
    if op == "crop":
        check(
            box
            and len(box) == 4
            and 0 <= box[0] < box[2] <= im.width
            and 0 <= box[1] < box[3] <= im.height,
            "crop",
        )
        return png(im.crop(tuple(box)))
    if op == "grayscale":
        return png(im.convert("LA"))
    check(1 <= size <= 2048, "pixel_limit")
    im.thumbnail((size, size))
    return png(im)


@ops(
    "image",
    "compare diff similarity",
    "Compare RGBA pixels, render a difference mask or calculate dHash distance.",
)
def pair(s, op, left: str, right: str):
    a, b = [image(s, p)[1] for p in (left, right)]
    if op == "similarity":
        return {"distance": (dhash(a) ^ dhash(b)).bit_count()}
    if a.size != b.size:
        check(op == "compare", "dimension_mismatch")
        return dict(equal=False, reason="dimensions")
    diff = ImageChops.difference(a, b)
    r, g, b, alpha = diff.split()
    mask = ImageChops.lighter(ImageChops.lighter(r, g), ImageChops.lighter(b, alpha))
    if op == "diff":
        return png(mask)
    return dict(
        equal=mask.getbbox() is None,
        box=mask.getbbox(),
        changed_pixels=mask.width * mask.height - mask.histogram()[0],
        mean=ImageStat.Stat(diff).mean,
    )


@ops(
    "image",
    "contact_sheet find_similar",
    "Make 4-column tiles in input order or find pairs within a dHash threshold.",
)
def batch_images(s, op, paths: list[str], distance: int = 5):
    check(0 < len(paths) <= 64 and 0 <= distance <= 64, "image_limit")
    sheet = Image.new("RGBA", (4 * 160, 160 * ((len(paths) + 3) // 4)))
    hashes = []
    for i, p in enumerate(paths):
        im = image(s, p)[1]
        if op == "contact_sheet":
            im.thumbnail((160, 160))
            sheet.paste(im, (i % 4 * 160, i // 4 * 160))
        else:
            hashes.append((p, dhash(im)))
    if op == "contact_sheet":
        return png(sheet)
    return [
        (p, q, (a ^ b).bit_count())
        for (p, a), (q, b) in itertools.combinations(hashes, 2)
        if (a ^ b).bit_count() <= distance
    ]


@ops(
    "image",
    "extract_frame",
    "Optional --ffmpeg ABSOLUTE_PATH. One PNG frame at seconds from a small local MP4, piped input only.",
)
def frame(s, op, path: str, seconds: float = 0):
    check(s.engine.ffmpeg and 0 <= seconds <= 3600, "video_disabled_or_invalid")
    raw = s.read(path, 32 * MIB)
    check(raw[4:8] == b"ftyp", "mp4_only")
    result = subprocess.run(
        [
            s.engine.ffmpeg,
            "-v",
            "error",
            "-protocol_whitelist",
            "pipe",
            "-threads",
            "1",
            "-max_pixels",
            "12000000",
            "-f",
            "mov",
            "-i",
            "pipe:0",
            "-ss",
            str(seconds),
            "-frames:v",
            "1",
            "-vf",
            "scale=640:-2",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "pipe:1",
        ],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=12,
    )
    check(
        not result.returncode and result.stdout.startswith(b"\x89PNG"),
        "frame_unavailable",
    )
    return payload(result.stdout, "image/png")


@ops("archive", "extract", "Return one ZIP member as base64 without writing any files.")
def extract(s, op, path: str, member: str):
    z, files = zip_index(s, path)
    with z:
        check(files[member].file_size <= 6 * MIB, "member_limit")
        return payload(z.read(member), "application/octet-stream")
