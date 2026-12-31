#!/usr/bin/env python3
"""Extract dual-boot payload partition images from a GooglebookOS raw GPT image.

Usage:
    python scripts/windows/Extract-A51Payload.py a51-googlebookos-usb-<version>.img payload

Outputs:
    payload/super.img
    payload/metadata.img
    payload/misc.img
    payload/userdata.img
"""
import argparse
import struct
import sys
from pathlib import Path

WANTED = ("super", "metadata", "misc", "userdata")
CHUNK = 8 * 1024 * 1024


def read_partitions(f):
    f.seek(512)
    hdr = f.read(92)
    if hdr[:8] != b"EFI PART":
        raise SystemExit("Not a GPT disk image: missing EFI PART at LBA 1")
    entries_lba, count, entry_size = struct.unpack_from("<QII", hdr, 72)
    f.seek(entries_lba * 512)
    table = f.read(count * entry_size)
    parts = []
    for i in range(count):
        e = table[i * entry_size:(i + 1) * entry_size]
        if e[:16] == b"\0" * 16:
            continue
        first, last = struct.unpack_from("<QQ", e, 32)
        name = e[56:128].decode("utf-16le", "ignore").split("\0", 1)[0]
        parts.append((name, first * 512, (last - first + 1) * 512))
    return parts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image", type=Path, help="8 GiB raw .img file")
    ap.add_argument("outdir", type=Path, help="output payload directory")
    args = ap.parse_args()

    if not args.image.is_file():
        raise SystemExit(f"image not found: {args.image}")
    args.outdir.mkdir(parents=True, exist_ok=True)

    image_size = args.image.stat().st_size
    with args.image.open("rb") as f:
        parts = read_partitions(f)
        by_name = {name: (off, size) for name, off, size in parts}
        missing = [n for n in WANTED if n not in by_name]
        if missing:
            raise SystemExit("missing partitions: " + ", ".join(missing))

        for name in WANTED:
            off, size = by_name[name]
            if off + size > image_size:
                raise SystemExit(f"partition outside image: {name}")
            dst = args.outdir / f"{name}.img"
            print(f"extracting {name}: {size / 1048576:.1f} MiB", flush=True)
            f.seek(off)
            left = size
            with dst.open("wb") as w:
                while left:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        raise SystemExit(f"unexpected EOF while extracting {name}")
                    w.write(buf)
                    left -= len(buf)
            got = dst.stat().st_size
            if got != size:
                raise SystemExit(f"size mismatch for {name}: {got} != {size}")

    print("done:", args.outdir.resolve())


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
