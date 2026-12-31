#!/usr/bin/env python3
"""Patch the Book S A51ESP initramfs.cpio.gz.

Two optional, idempotent changes are supported:

1. One-shot userdata resize hook (default):
   After Android reaches sys.boot_completed=1 on the first boot, run the
   Android-shipped /system/bin/resize2fs on /dev/block/by-name/userdata as root.
   This fixes the Windows installer writing the small 3003 MiB userdata.img
   from the 8 GiB image into a much larger internal userdata partition.
   Marker: /media/esp/A51-RESIZE-DONE; log: /media/esp/a51-resize.log.
   Pass --no-resize-hook to disable.

2. --expected-ksu-version N:
   Rewrite /etc/sq2-ksu/expected-version (the version expected by
   ksu-framework-boot). Use 33355 for KernelSU-Next v3.4.2.

The cpio newc archive is rewritten in a single streaming pass; gzip is
re-compressed with level 6. All other entries are copied verbatim.
"""
import argparse
import gzip
import os
import sys
import time
from pathlib import Path

ANCHOR = b"exec native-handoff /newroot"
RESIZE_MARK = b"A51_RESIZE_START"

HOOK = b"""# A51 one-shot online userdata resize after Android mounts /data
if [ ! -f /media/esp/A51-RESIZE-DONE ]; then
    (
        _i=0
        _bc=""
        while [ "$_i" -lt 240 ]; do
            _bc="$(nsenter -t 1 -m -r -- /system/bin/getprop sys.boot_completed 2>/dev/null)"
            [ "$_bc" = "1" ] && break
            sleep 2
            _i=$((_i + 1))
        done
        {
            echo "A51_RESIZE_START boot_completed=$_bc"
            nsenter -t 1 -m -r -- /system/bin/resize2fs /dev/block/by-name/userdata
            _rc=$?
            echo "A51_RESIZE_RC=$_rc"
        } > /media/esp/a51-resize.log 2>&1
        if [ "$_rc" = "0" ]; then
            echo "OK" > /media/esp/A51-RESIZE-DONE
            sync
        fi
    ) &
fi
exec native-handoff /newroot"""


def parse_header(hdr: bytes):
    if len(hdr) != 110 or hdr[:6] != b"070701":
        raise ValueError("not a newc cpio header")
    return [int(hdr[6 + i * 8:14 + i * 8], 16) for i in range(13)]


def build_header(vals):
    return b"070701" + b"".join(f"{v:08x}".encode("ascii") for v in vals)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--expected-ksu-version", type=int)
    ap.add_argument("--no-resize-hook", action="store_true")
    args = ap.parse_args()

    if not args.input.is_file():
        raise SystemExit(f"input not found: {args.input}")

    # First pass: inspect init and expected-version entries.
    init_data = None
    expected_data = None
    with gzip.open(args.input, "rb") as f:
        while True:
            hdr = f.read(110)
            if len(hdr) < 110:
                break
            vals = parse_header(hdr)
            fs, ns = vals[6], vals[11]
            name = f.read(ns)[:-1].decode("utf-8", "replace")
            pad = (-(110 + ns)) % 4
            if pad:
                f.read(pad)
            data = b""
            if fs:
                data = f.read(fs)
                r = (-fs) % 4
                if r:
                    f.read(r)
            if name == "init":
                init_data = data
            elif name == "etc/sq2-ksu/expected-version":
                expected_data = data
            if name == "TRAILER!!!":
                break

    if init_data is None:
        raise SystemExit("init not found in archive")
    if args.expected_ksu_version is not None and expected_data is None:
        raise SystemExit("etc/sq2-ksu/expected-version not found in archive")

    patched_init = init_data
    if not args.no_resize_hook and RESIZE_MARK not in patched_init:
        if patched_init.count(ANCHOR) != 1:
            raise SystemExit(f"unexpected init anchor count: {patched_init.count(ANCHOR)}")
        patched_init = patched_init.replace(ANCHOR, HOOK, 1)
    expected_new = None
    if args.expected_ksu_version is not None:
        expected_new = f"{args.expected_ksu_version}\n".encode("ascii")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    count = 0
    with gzip.open(args.input, "rb") as f, open(args.output, "wb") as raw, \
            gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as out:
        while True:
            hdr = f.read(110)
            if len(hdr) < 110:
                break
            vals = parse_header(hdr)
            fs, ns = vals[6], vals[11]
            name_raw = f.read(ns)
            name = name_raw[:-1].decode("utf-8", "replace")
            n_pad = (-(110 + ns)) % 4
            n_pad_bytes = f.read(n_pad) if n_pad else b""
            data = b""
            d_pad = b""
            if fs:
                data = f.read(fs)
                r = (-fs) % 4
                if r:
                    d_pad = f.read(r)
            count += 1
            new_data = None
            if name == "init":
                new_data = patched_init
            elif name == "etc/sq2-ksu/expected-version" and expected_new is not None:
                new_data = expected_new
            if new_data is not None:
                data = new_data
                fs = len(data)
                vals[6] = fs
                hdr = build_header(vals)
                d_pad = b"\0" * ((-fs) % 4)
            out.write(hdr)
            out.write(name_raw)
            if n_pad_bytes:
                out.write(n_pad_bytes)
            if data:
                out.write(data)
            if d_pad:
                out.write(d_pad)
            if name == "TRAILER!!!":
                break

    print(f"entries={count} elapsed={time.time() - t0:.1f}s")
    print(f"init_resize_hook={'yes' if (not args.no_resize_hook) else 'no'}")
    if expected_new is not None:
        print(f"expected_ksu_version={args.expected_ksu_version}")
    print(f"output={args.output} ({os.path.getsize(args.output)} bytes)")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
