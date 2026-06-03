#!/usr/bin/env bash
# Rockbox iPod 5G (Video) UI Simulator — macOS Build Script
#
# Follows the official Rockbox build flow:
#   configure → make → make fullinstall → ./rockboxui
#
# Requirements:
#   brew install sdl2
#   xcode-select --install
#
# Usage:
#   cd podissimo && chmod +x build-simulator.sh && ./build-simulator.sh

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SRC_DIR="$(dirname "$SCRIPT_DIR")"          # repo root IS the source
BUILD_DIR="$SCRIPT_DIR/build"

echo "=== Rockbox Podissimo Simulator Build ==="
echo ""

# ── 1. Dependencies ───────────────────────────────────────────────────────────
echo "[1/4] Checking dependencies..."
command -v brew >/dev/null || { echo "ERROR: install Homebrew first"; exit 1; }
brew install sdl2 2>/dev/null || true

CC_BIN=$(xcrun --find cc 2>/dev/null) || {
    echo "ERROR: Xcode CLT missing. Run: xcode-select --install"; exit 1; }
AR_BIN=$(xcrun --find ar 2>/dev/null)
MACOS_SDK=$(xcrun --show-sdk-path 2>/dev/null)

# Rockbox configure probes for versioned gcc binaries (gcc-15, gcc-21, etc).
# Create clang wrappers for all plausible versions. Each wrapper:
#   - injects -isysroot so system headers are found under the macOS SDK
#   - suppresses _FORTIFY_SOURCE macros that clash with Rockbox's strlcpy
#   - strips -lgcc (GCC runtime; clang uses compiler-rt instead)
LOCALBIN="$SCRIPT_DIR/.bin"
mkdir -p "$LOCALBIN"
for VER in 12 13 14 15 16 17 18 19 20 21 22 23 24 25; do
    cat > "$LOCALBIN/gcc-$VER" <<WRAP
#!/bin/bash
args=()
for a in "\$@"; do [[ "\$a" == "-lgcc" ]] || args+=("\$a"); done
exec "$CC_BIN" -isysroot "$MACOS_SDK" -D_FORTIFY_SOURCE=0 -D_USE_FORTIFY_LEVEL=0 "\${args[@]}"
WRAP
    chmod +x "$LOCALBIN/gcc-$VER"
    printf '#!/bin/bash\nexec "%s" "$@"\n' "$AR_BIN" > "$LOCALBIN/gcc-ar-$VER"
    chmod +x "$LOCALBIN/gcc-ar-$VER"
done
printf '#!/bin/bash\nexec ranlib "$@"\n' > "$LOCALBIN/gcc-ranlib"
chmod +x "$LOCALBIN/gcc-ranlib"
export PATH="$LOCALBIN:$PATH"
echo "  Compiler: $CC_BIN  SDK: $MACOS_SDK"
echo ""

# ── 2. Configure ──────────────────────────────────────────────────────────────
echo "[2/4] Configuring iPod Video (5G) simulator..."
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"
cd "$BUILD_DIR"
# 22 = ipod5g, S = Simulator
# --sdl-threads: use POSIX threads for context switching instead of sigaltstack
# (sigaltstack is restricted on macOS ARM64/Apple Silicon, returns EPERM)
printf "22\nS\n" | "$SRC_DIR/tools/configure" --sdl-threads || {
    echo "ERROR: configure failed."
    echo "Try manually: cd '$BUILD_DIR' && '$SRC_DIR/tools/configure'"
    exit 1
}
echo ""

# ── 3. Build ──────────────────────────────────────────────────────────────────
echo "[3/4] Building (5-10 min)..."

# Pre-generate headers with ordering dependencies before parallel make
make "$BUILD_DIR/lang/lang.h"              2>&1 | grep -v '^cc:\|warning:' || true
make "$BUILD_DIR/rbversion.h"              2>&1 | grep -v '^cc:\|warning:' || true
make "$BUILD_DIR/lang/max_language_size.h" 2>&1 | grep -v '^cc:\|warning:' || true

# -k: keep going past cRSID codec (GCC nested functions, unsupported by clang)
make -k -j"$(sysctl -n hw.logicalcpu)" 2>&1 | grep -v '^cc:\|warning:'

[ -f "$BUILD_DIR/rockboxui" ] || {
    echo "ERROR: rockboxui not produced."; exit 1; }

# Official step: install Rockbox into simdisk/
echo "Running make fullinstall..."
make fullinstall 2>&1 | tail -5
echo ""

# ── 4. Install theme ──────────────────────────────────────────────────────────
echo "[4/4] Installing Podissimo theme..."
SIMDISK="$BUILD_DIR/simdisk/.rockbox"
THEME_SRC="$SCRIPT_DIR/.rockbox"
mkdir -p "$SIMDISK/themes" "$SIMDISK/wps/podissimo"
cp "$THEME_SRC/themes/podissimo.cfg" "$SIMDISK/themes/"
cp "$THEME_SRC/wps/podissimo.wps"   "$SIMDISK/wps/"
cp "$THEME_SRC/wps/podissimo.sbs"   "$SIMDISK/wps/"
cp "$THEME_SRC/wps/podissimo.fms"   "$SIMDISK/wps/"
[ -f "$THEME_SRC/wps/podissimo_alt.wps" ] && \
    cp "$THEME_SRC/wps/podissimo_alt.wps" "$SIMDISK/wps/"
if ls "$THEME_SRC/wps/podissimo/"*.bmp >/dev/null 2>&1; then
    cp "$THEME_SRC/wps/podissimo/"*.bmp "$SIMDISK/wps/podissimo/"
fi

echo ""
echo "=== Done ==="
echo ""
echo "Launch the simulator:"
echo "  ./run-simulator.sh"
echo ""
echo "In simulator: Settings → Theme Settings → Browse Themes → Podissimo"
