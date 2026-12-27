#!/bin/sh
# 把网页放进外壳（docs/ipad-shell.md 第 13 节）：sh ipad/pages.sh <目标目录>。编译外壳时由 Xcode 跑（project.yml）。
# 和 Mac 应用用的是同一份文件；Mac 上由服务端现写的两处在这里写好：首页里的占位，和 version.js。
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
out="$1"
version() { sed -n "s/^$1 = [\"']\{0,1\}\([^\"']*\)[\"']\{0,1\}$/\1/p" "$root/$2" | head -1; }
app="$(version __version__ whiteboard/__init__.py)"
sdk="$(version __version__ packages/inksync/inksync/__init__.py)"
protocol="$(version PROTOCOL packages/inksync/inksync/server.py)"
[ -n "$app" ] && [ -n "$sdk" ] && [ -n "$protocol" ] || { echo "pages.sh：读不出版本号" >&2; exit 1; }
rm -rf "$out"
mkdir -p "$out"
cp -R "$root/whiteboard/web/static" "$out/static"
cp -R "$root/packages/inksync/inksync/web" "$out/inksync"
sed -e "s/{{ROLE}}/ipad/" -e "s/{{PERMS}}//" -e "s/{{BUILD}}/$app/" "$root/whiteboard/web/index.html" >"$out/index.html"
cat >"$out/inksync/version.js" <<JS
export const VERSION = "$sdk";
export const BUILD = "$app";
export const PROTOCOL = $protocol;
JS
