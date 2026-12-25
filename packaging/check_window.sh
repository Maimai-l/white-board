#!/bin/bash
# 打开真正的 Mac 窗口核对一遍（whiteboard/windowcheck.py）：check_window.sh <输出目录> <启动应用的命令…>
# 用自己的 HOME 和存储目录，不碰这台机器上已有的配置和白板。两分钟没有结果算没通过。
set -euo pipefail
out=$1
shift
rm -rf "$out"
mkdir -p "$out"
out=$(cd "$out" && pwd)
home=$(mktemp -d)
export HOME=$home CFFIXED_USER_HOME=$home
"$@" --port 8879 --no-bonjour --no-mdns --data-dir "$home/data" --check-window "$out" > "$out/app.log" 2>&1 &
pid=$!
for _ in $(seq 1 240); do
  [ -s "$out/result.json" ] && break
  kill -0 $pid 2>/dev/null || break
  sleep 0.5
done
# 写完结果窗口会自己关；没关掉就停掉它
for _ in $(seq 1 20); do
  kill -0 $pid 2>/dev/null || break
  sleep 0.5
done
kill $pid 2>/dev/null || true
rm -rf "$home"
if [ ! -s "$out/result.json" ]; then
  tail -n 40 "$out/app.log"
  echo "::error::窗口没有打开，或者两分钟没有查完"
  exit 1
fi
cat "$out/result.json"
python3 - "$out/result.json" <<'PY'
import json, sys
result = json.load(open(sys.argv[1], encoding="utf-8"))
for problem in result["problems"]:
    print(f"::error::Mac 窗口里：{problem}")
raise SystemExit(0 if result["ok"] else 1)
PY
