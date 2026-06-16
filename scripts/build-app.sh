#!/usr/bin/env bash
# Build Sentinel.app — a native macOS .app bundle that launches the FastAPI
# server in the background and opens the dashboard in a chromeless window.
#
# Usage:
#   ./scripts/build-app.sh
# Then drag /Applications/Sentinel.app (or wherever it's placed) to your dock.

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_DIR="${1:-/Applications/Sentinel.app}"
PORT="${SENTINEL_PORT:-8765}"

echo "Building Sentinel.app at: $APP_DIR"
echo "Project root:             $PROJECT_ROOT"

# Wipe + scaffold
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS"
mkdir -p "$APP_DIR/Contents/Resources"

# ---------- Info.plist ----------
cat > "$APP_DIR/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>             <string>Sentinel</string>
  <key>CFBundleDisplayName</key>      <string>Sentinel</string>
  <key>CFBundleIdentifier</key>       <string>com.example.sentinel</string>
  <key>CFBundleVersion</key>          <string>0.2.0</string>
  <key>CFBundleShortVersionString</key><string>0.2.0</string>
  <key>CFBundlePackageType</key>      <string>APPL</string>
  <key>CFBundleExecutable</key>       <string>sentinel-launcher</string>
  <key>CFBundleIconFile</key>         <string>sentinel.icns</string>
  <key>LSMinimumSystemVersion</key>   <string>11.0</string>
  <key>LSUIElement</key>              <false/>
  <key>NSHighResolutionCapable</key>  <true/>
</dict>
</plist>
PLIST

# ---------- launcher script ----------
cat > "$APP_DIR/Contents/MacOS/sentinel-launcher" <<LAUNCHER
#!/usr/bin/env bash
# Sentinel launcher.
#  1. If uvicorn isn't already serving on :$PORT, start it in the background.
#  2. Wait for it to come up, then open the dashboard in a chromeless window.
set -e

PROJECT_ROOT="$PROJECT_ROOT"
PORT=$PORT
URL="http://localhost:\$PORT"
LOG_DIR="\$PROJECT_ROOT/data"
mkdir -p "\$LOG_DIR"
LOG="\$LOG_DIR/sentinel-web.log"

cd "\$PROJECT_ROOT"

# Is something already listening on the port?
if ! lsof -nP -iTCP:\$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  # Find uv (Homebrew default first, then PATH)
  UV_BIN=""
  for candidate in /opt/homebrew/bin/uv /usr/local/bin/uv "\$HOME/.local/bin/uv"; do
    if [ -x "\$candidate" ]; then UV_BIN="\$candidate"; break; fi
  done
  if [ -z "\$UV_BIN" ]; then UV_BIN="\$(command -v uv || true)"; fi
  if [ -z "\$UV_BIN" ]; then
    osascript -e 'display alert "Sentinel" message "uv not found. Install with: brew install uv" as critical'
    exit 1
  fi

  # Launch uvicorn fully detached so closing the window doesn't kill the server.
  nohup "\$UV_BIN" run uvicorn sentinel.web.main:app \\
    --host 127.0.0.1 --port \$PORT \\
    >> "\$LOG" 2>&1 &
  disown

  # Wait up to 10s for the port to come up.
  for i in {1..20}; do
    sleep 0.5
    if lsof -nP -iTCP:\$PORT -sTCP:LISTEN >/dev/null 2>&1; then break; fi
  done
fi

# Prefer Chrome's --app flag for a chromeless window with its own dock identity.
CHROME=""
for candidate in \\
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \\
  "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser" \\
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge" \\
  "/Applications/Chromium.app/Contents/MacOS/Chromium"; do
  if [ -x "\$candidate" ]; then CHROME="\$candidate"; break; fi
done

if [ -n "\$CHROME" ]; then
  USER_DATA="\$HOME/Library/Application Support/Sentinel/chrome-profile"
  mkdir -p "\$USER_DATA"
  exec "\$CHROME" --app="\$URL" \\
    --user-data-dir="\$USER_DATA" \\
    --window-size=1440,900 \\
    --disable-features=TranslateUI \\
    >/dev/null 2>&1
else
  # Fallback: open in default browser. No dedicated window, but works.
  open "\$URL"
fi
LAUNCHER
chmod +x "$APP_DIR/Contents/MacOS/sentinel-launcher"

# ---------- icon ----------
# Generate a simple icon: dark background, cyan "S".
ICON_TMP="$(mktemp -d)"
PNG="$ICON_TMP/icon.png"
ICONSET="$ICON_TMP/sentinel.iconset"
mkdir -p "$ICONSET"

# Use Python's Pillow if available, else fall back to a SF Symbol via sips.
python3 - <<PY 2>/dev/null || true
from PIL import Image, ImageDraw, ImageFont
size = 1024
img = Image.new("RGBA", (size, size), (10, 11, 13, 255))
d = ImageDraw.Draw(img)
# rounded corner mask
from PIL import ImageOps
mask = Image.new("L", (size, size), 0)
ImageDraw.Draw(mask).rounded_rectangle((0, 0, size, size), radius=220, fill=255)
img.putalpha(mask)
# cyan border
d.rounded_rectangle((40, 40, size - 40, size - 40), radius=180, outline=(34, 211, 238, 255), width=18)
# big "S"
try:
    f = ImageFont.truetype("/System/Library/Fonts/SFNSMono.ttf", 640)
except Exception:
    try:
        f = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 640)
    except Exception:
        f = ImageFont.load_default()
text = "S"
bbox = d.textbbox((0, 0), text, font=f)
w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
d.text(((size - w) / 2 - bbox[0], (size - h) / 2 - bbox[1] - 30), text, font=f, fill=(230, 232, 235, 255))
img.save("$PNG")
PY

if [ ! -f "$PNG" ]; then
  echo "Pillow not installed; building a plain icon via sips."
  # Make a 1024 dark-grey square as a fallback
  /usr/bin/sips -s format png --resampleHeightWidth 1024 1024 \
    /System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/ExecutableBinaryIcon.icns \
    --out "$PNG" >/dev/null 2>&1 || true
fi

if [ -f "$PNG" ]; then
  for sz in 16 32 64 128 256 512 1024; do
    sips -z $sz $sz "$PNG" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  done
  # Apple wants 16,32,32,64,128,256,256,512,512,1024 named with @2x for retina.
  cp "$ICONSET/icon_32x32.png"   "$ICONSET/icon_16x16@2x.png"
  cp "$ICONSET/icon_64x64.png"   "$ICONSET/icon_32x32@2x.png"
  cp "$ICONSET/icon_256x256.png" "$ICONSET/icon_128x128@2x.png"
  cp "$ICONSET/icon_512x512.png" "$ICONSET/icon_256x256@2x.png"
  cp "$ICONSET/icon_1024x1024.png" "$ICONSET/icon_512x512@2x.png"
  iconutil -c icns "$ICONSET" -o "$APP_DIR/Contents/Resources/sentinel.icns"
fi

rm -rf "$ICON_TMP"

echo
echo "Built: $APP_DIR"
echo
echo "Drag $APP_DIR to your Dock. Double-clicking it will:"
echo "  1) Start the FastAPI server on http://localhost:$PORT (if not already running)"
echo "  2) Open the dashboard in its own window"
echo
echo "Server logs land in: $PROJECT_ROOT/data/sentinel-web.log"
