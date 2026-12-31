#!/usr/bin/env bash
# Build the Book S (a51) kernel with KernelSU-Next v3.4.2 enabled.
#
# Expected workspace layout (matches CerteKim's script conventions):
#
#   <workspace>/googlebookos-xiaomi-book-s-12.4   (this repo)
#   <workspace>/references/googlebookos_surface_pro_x
#
# Usage:
#   bash scripts/linux/Build-A51KsuKernel.sh
#
# Optional environment:
#   WORK=$HOME/work/a51     kernel source / build work dir
#   OUT=$REPO/out/ksu       output dir (ignored by git)
#   JOBS=$(nproc)           make job count
#
# No sudo is used. If downloads need a proxy, export http_proxy/https_proxy
# in the environment before running this script.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"
WORK="${WORK:-$HOME/work/a51}"
WS="${WS:-$(dirname "$REPO_ROOT")}"
REF_DIR="${REF_DIR:-$WS/references/googlebookos_surface_pro_x}"
OUT="${OUT:-$REPO_ROOT/out/ksu}"
KSU_TAG="${KSU_TAG:-v3.4.2}"
KSU_VC="${KSU_VC:-33355}"

mkdir -p "$OUT" "$WORK"

echo "== 0. check tools =="
REQUIRED=(git curl python3 sha256sum make clang ld.lld llvm-ar llvm-objcopy
          aarch64-linux-gnu-gcc aarch64-linux-gnu-objcopy dtc bc bison flex
          cpio zstd xz tar gzip file rsync depmod)
MISSING=()
for t in "${REQUIRED[@]}"; do
    command -v "$t" >/dev/null 2>&1 || MISSING+=("$t")
done
if [ "${#MISSING[@]}" -gt 0 ]; then
    echo "ERROR: missing tools: ${MISSING[*]}" >&2
    echo "Install the build dependencies from scripts/linux/Prepare-A51BuildEnv.sh first." >&2
    exit 1
fi

if [ ! -d "$REF_DIR/.git" ]; then
    echo "ERROR: missing upstream reference checkout: $REF_DIR" >&2
    echo "Clone https://github.com/lhf1a/googlebookos_surface_pro_x into $REF_DIR" >&2
    exit 1
fi

echo "== 1. reset kernel tree to the upstream baseline =="
KDIR="$WORK/kernel/linux-6.18.60"
if [ -d "$KDIR/.git" ]; then
    BASE_COMMIT="$(git -C "$KDIR" log --format='%H %s' | awk '/googlebookos baseline patch/{print $1; exit}')"
    if [ -n "$BASE_COMMIT" ]; then
        git -C "$KDIR" reset --hard "$BASE_COMMIT" >/dev/null
        git -C "$KDIR" clean -fd >/dev/null
        echo "reset to $BASE_COMMIT (untracked files cleaned)"
    fi
fi

echo "== 2. fetch kernel sources + Book S panel driver =="
WORK="$WORK" REPO_DIR="$WS" bash "$REPO_ROOT/scripts/linux/Fetch-A51KernelSources.sh"
WORK="$WORK" bash "$REPO_ROOT/scripts/linux/Port-A51PanelDriver.sh"

echo "== 3. apply KernelSU-Next $KSU_TAG ($KSU_VC) =="
python3 "$REPO_ROOT/scripts/linux/Apply-A51KsuNext.py" \
    --work "$WORK" --tag "$KSU_TAG" --version-code "$KSU_VC"

echo "== 4. build kernel + modules =="
set +e
JOBS="${JOBS:-$(nproc)}" WORK="$WORK" REPO="$WS" REPO_DIR="$WS" REF_DIR="$REF_DIR" \
    bash "$REPO_ROOT/scripts/linux/Build-A51Kernel.sh" --clean-config 2>&1 | tee "$OUT/build.log"
rc=${PIPESTATUS[0]}
set -e
if [ "$rc" -ne 0 ]; then
    echo "BUILD FAILED rc=$rc; see $OUT/build.log" >&2
    exit "$rc"
fi

echo "== 5. collect artifacts =="
cp -f "$WORK/out/kernel/Image" "$OUT/Image-ksu"
cp -f "$WORK/out/kernel/config-a51" "$OUT/config-a51-ksu"
cp -f "$WORK/out/kernel/build.log" "$OUT/kernel-build.log" 2>/dev/null || true
cp -f "$WORK/out/kernel/modules.log" "$OUT/kernel-modules.log" 2>/dev/null || true
sha256sum "$OUT/Image-ksu" | tee "$OUT/Image-ksu.sha256"
grep -E "^CONFIG_KSU|^CONFIG_LRU_GEN" "$OUT/config-a51-ksu" | tee "$OUT/ksu-config.txt" || true
echo "DONE: $OUT/Image-ksu"
