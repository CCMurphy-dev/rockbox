#!/usr/bin/env bash
# Run the Rockbox iPod 5G simulator with the Podissimo theme.
# Run build-simulator.sh first.

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="$SCRIPT_DIR/build"
SIM_ROCKBOX="$BUILD_DIR/simdisk/.rockbox"
THEME_SRC="$SCRIPT_DIR/.rockbox"

if [ ! -f "$BUILD_DIR/rockboxui" ]; then
    echo "Simulator not built yet. Run: ./build-simulator.sh"
    exit 1
fi

echo "Regenerating SF Symbol icon strips..."
swift "$SCRIPT_DIR/gen-icons.swift" 2>&1 | sed 's/^/  /'

echo "Syncing theme files..."
mkdir -p "$SIM_ROCKBOX/themes" "$SIM_ROCKBOX/wps/podissimo"
cp "$THEME_SRC/themes/podissimo.cfg" "$SIM_ROCKBOX/themes/"
cp "$THEME_SRC/wps/podissimo.wps"   "$SIM_ROCKBOX/wps/"
cp "$THEME_SRC/wps/podissimo.sbs"   "$SIM_ROCKBOX/wps/"
cp "$THEME_SRC/wps/podissimo.fms"   "$SIM_ROCKBOX/wps/"
[ -f "$THEME_SRC/wps/podissimo_alt.wps" ] && \
    cp "$THEME_SRC/wps/podissimo_alt.wps" "$SIM_ROCKBOX/wps/"
if ls "$THEME_SRC/wps/podissimo/"*.bmp >/dev/null 2>&1; then
    cp "$THEME_SRC/wps/podissimo/"*.bmp "$SIM_ROCKBOX/wps/podissimo/"
fi

# Bootstrap theme config on first run (or after a clean build wipes simdisk)
CONFIG="$SIM_ROCKBOX/config.cfg"
if [ ! -f "$CONFIG" ]; then
    cp "$THEME_SRC/themes/podissimo.cfg" "$CONFIG"
    echo "  Theme config bootstrapped."
fi

echo "Launching Rockbox simulator (iPod 5G, 320×240)..."
cd "$BUILD_DIR"
./rockboxui
