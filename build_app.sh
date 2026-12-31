#!/bin/bash
# 生成 MacToolbox.app（双击运行的 macOS 桌面应用包）
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APP="$DIR/MacToolbox.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/app"

cp "$DIR/app.py" "$DIR/core.py" "$DIR/widgets.py" \
   "$DIR/views_monitor.py" "$DIR/views_info.py" "$DIR/views_manage.py" \
   "$APP/Contents/Resources/app/"
cp -R "$DIR/vendor" "$APP/Contents/Resources/app/vendor"
cp "$DIR/DESIGN.md" "$APP/Contents/Resources/app/" 2>/dev/null || true

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>MacToolbox</string>
  <key>CFBundleDisplayName</key><string>MacToolbox</string>
  <key>CFBundleIdentifier</key><string>cn.workbuddy.mactoolbox</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>MacToolbox</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
</dict>
</plist>
PLIST

cat > "$APP/Contents/MacOS/MacToolbox" <<'LAUNCHER'
#!/bin/bash
APPDIR="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
CANDIDATES=(python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3)
for PY in "${CANDIDATES[@]}"; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "import tkinter" >/dev/null 2>&1; then
    exec "$PY" "$APPDIR/app.py" "$@"
  fi
done
osascript -e 'display dialog "MacToolbox 需要带 Tkinter 的 Python3。请在终端执行: brew install python-tk" buttons {"好"} default button 1 with icon stop'
exit 1
LAUNCHER
chmod +x "$APP/Contents/MacOS/MacToolbox"
echo "已生成: $APP"