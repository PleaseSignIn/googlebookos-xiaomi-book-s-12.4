#!/usr/bin/env python3
"""Replace drivers/kernelsu with a pinned KernelSU-Next release.

Run after Fetch-A51KernelSources.sh (and Port-A51PanelDriver.sh) and before
Build-A51Kernel.sh. The kernel tree is expected at $WORK/kernel/linux-6.18.60.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

KSU_NEXT_URL = "https://github.com/KernelSU-Next/KernelSU-Next.git"


def run(cmd):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=Path(os.environ.get("WORK", str(Path.home() / "work" / "a51"))))
    ap.add_argument("--kernel-tree", type=Path)
    ap.add_argument("--ksu-src", type=Path)
    ap.add_argument("--tag", default="v3.4.2")
    ap.add_argument("--version-code", type=int, default=33355)
    ap.add_argument("--no-commit", action="store_true")
    args = ap.parse_args()

    kdir = args.kernel_tree or (args.work / "kernel" / "linux-6.18.60")
    ksu_src = args.ksu_src or (args.work / "ref" / "KernelSU-Next")
    if not (kdir / ".git").is_dir():
        raise SystemExit(f"kernel tree is not a git checkout: {kdir}")

    if not (ksu_src / ".git").is_dir():
        ksu_src.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--depth", "1", "--branch", args.tag, KSU_NEXT_URL, str(ksu_src)])
    else:
        run(["git", "-C", str(ksu_src), "fetch", "--depth", "1", "origin",
             f"refs/tags/{args.tag}"])
        run(["git", "-C", str(ksu_src), "checkout", "-q", "--detach", "FETCH_HEAD"])

    kernel_src = ksu_src / "kernel"
    if not (kernel_src / "Kbuild").is_file():
        raise SystemExit(f"invalid KernelSU-Next checkout (missing kernel/Kbuild): {ksu_src}")

    dst = kdir / "drivers" / "kernelsu"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        kernel_src,
        dst,
        ignore=shutil.ignore_patterns("*.o", "*.ko", "*.mod*", ".*.cmd",
                                      "Module.symvers", "modules.order", ".git"),
    )

    kbuild = dst / "Kbuild"
    text = kbuild.read_text(encoding="utf-8")
    text, n_ver = re.subn(r"^KSU_VERSION_FALLBACK\s*:=\s*.*$",
                          f"KSU_VERSION_FALLBACK := {args.version_code}", text, flags=re.M)
    text, n_tag = re.subn(r"^KSU_VERSION_TAG_FALLBACK\s*:=\s*.*$",
                          f"KSU_VERSION_TAG_FALLBACK := {args.tag}", text, flags=re.M)
    if n_ver != 1 or n_tag != 1:
        raise SystemExit(f"unexpected KernelSU-Next Kbuild fallback layout (ver={n_ver}, tag={n_tag})")
    kbuild.write_text(text, encoding="utf-8")

    makefile = kdir / "drivers" / "Makefile"
    s = makefile.read_text(encoding="utf-8")
    if "kernelsu/" not in s:
        makefile.write_text(s.rstrip("\n") + "\nobj-$(CONFIG_KSU) += kernelsu/\n", encoding="utf-8")

    kconfig = kdir / "drivers" / "Kconfig"
    s = kconfig.read_text(encoding="utf-8")
    if 'drivers/kernelsu/Kconfig' not in s:
        idx = s.rfind("endmenu")
        if idx < 0:
            raise SystemExit("drivers/Kconfig has no endmenu")
        kconfig.write_text(s[:idx] + 'source "drivers/kernelsu/Kconfig"\n' + s[idx:], encoding="utf-8")

    if not args.no_commit:
        run(["git", "-C", str(kdir), "add", "-A", "drivers/kernelsu", "drivers/Kconfig", "drivers/Makefile"])
        staged = subprocess.run(["git", "-C", str(kdir), "diff", "--cached", "--quiet"]).returncode != 0
        if staged:
            run(["git", "-C", str(kdir), "-c", "user.name=a51-port",
                 "-c", "user.email=a51-port@localhost", "commit", "-q", "-m",
                 f"kernelsu: update to KernelSU-Next {args.tag} ({args.version_code})"])
    print(f"Applied KernelSU-Next {args.tag} ({args.version_code}) to {dst}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
