#!/bin/bash
# MacToolbox 命令行启动：自动选择带 Tkinter 的 python3
DIR="$(cd "$(dirname "$0")" && pwd)"
for PY in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if command -v "$PY" >/dev/null 2>&1 && "$PY" -c "import tkinter" >/dev/null 2>&1; then
    exec "$PY" "$DIR/app.py" "$@"
  fi
done
echo "未找到带 Tkinter 的 Python3。请安装：brew install python-tk" >&2
exit 1