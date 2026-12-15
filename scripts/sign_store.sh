#!/bin/bash
### 本地签名打包（商店提交用）
###
### 私钥只在本机使用，不进 GitHub Secrets、不进 CI、不进仓库。
###
### 用法：
###   SIGN_KEY=~/fnos-sign/developer.key \
###   SIGN_CERT=~/fnos-sign/developer.crt \
###   FNPACK=~/bin/fnpack \
###   bash scripts/sign_store.sh 1.3.1-5 x86
###
### 参数：<版本> [架构 x86|arm]
### 可选环境变量：META=<本地 runtime-x.y.z.meta 路径>（不给则从 Release 下载）
###   RUNTIME_TAR=<本地 hindsight-runtime-*.tar.zst>（不给则从 Release 下载）
###   BUNDLE=1（默认）自带运行时；BUNDLE=0 只打轻量包
set -euo pipefail

VER="${1:?用法: sign_store.sh <版本> <x86|arm>}"
ARCH="${2:-x86}"
case "$ARCH" in x86|arm) ;; *) echo "架构只能是 x86 或 arm" >&2; exit 1 ;; esac
case "$ARCH" in arm) SUF="-arm" ;; *) SUF="" ;; esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
: "${SIGN_KEY:?缺少 SIGN_KEY（私钥路径）}"
: "${SIGN_CERT:?缺少 SIGN_CERT（证书路径）}"
[ -f "$SIGN_KEY" ]  || { echo "私钥不存在: $SIGN_KEY" >&2;  exit 1; }
[ -f "$SIGN_CERT" ] || { echo "证书不存在: $SIGN_CERT" >&2; exit 1; }

META="${META:-}"
if [ -z "$META" ]; then
    TMPMETA="$(mktemp -d)"
    META="$TMPMETA/runtime-${VER}${SUF}.meta"
    ASSET="runtime-${VER}${SUF}.meta"
    URLS=(
        "https://gh-proxy.com/https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET}"
        "https://ghfast.top/https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET}"
        "https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET}"
    )
    OK=0
    for u in "${URLS[@]}"; do
        echo "[sign] 下载 meta：$u"
        # --http1.1：部分网络下小文件走 HTTP/2 会被中途断开
        if curl -fsSL --http1.1 --retry 2 --retry-delay 2 -o "$META" "$u"; then OK=1; break; fi
        echo "[sign]   该源失败，换下一个" >&2
    done
    [ "$OK" = 1 ] || { echo "[sign] 三个源都失败。Release 里必须有 $ASSET" >&2; exit 1; }
fi

[ -f "$META" ] || { echo "meta 不存在: $META" >&2; exit 1; }

# 默认打自带运行时的包（安装不联网），需要 runtime tar.zst 本体
BUNDLE="${BUNDLE:-1}"
if [ "$BUNDLE" = "1" ]; then
    RUNTIME_TAR="${RUNTIME_TAR:-}"
    if [ -z "$RUNTIME_TAR" ]; then
        TMPRT="${TMPMETA:-$(mktemp -d)}"
        RUNTIME_TAR="$TMPRT/hindsight-runtime-${VER}${SUF}.tar.zst"
        if [ ! -f "$RUNTIME_TAR" ]; then
            ASSET_RT="hindsight-runtime-${VER}${SUF}.tar.zst"
            OK=0
            for u in \
                "https://gh-proxy.com/https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET_RT}" \
                "https://ghfast.top/https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET_RT}" \
                "https://github.com/aaiuh/hindsight-fnos/releases/download/v${VER}/${ASSET_RT}"; do
                echo "[sign] 下载运行时：$u"
                if curl -fL --retry 2 --retry-delay 3 -C - -o "$RUNTIME_TAR" "$u"; then OK=1; break; fi
                echo "[sign]   该源失败，换下一个" >&2
            done
            [ "$OK" = 1 ] || { echo "[sign] 运行时下载失败；可先用 RUNTIME_TAR=<本地 tar.zst> 指定" >&2; exit 1; }
        fi
    fi
    [ -f "$RUNTIME_TAR" ] || { echo "运行时 tar 不存在: $RUNTIME_TAR" >&2; exit 1; }
    FPK_ARG="$RUNTIME_TAR"
else
    FPK_ARG="$META"
fi

echo "[sign] 版本 $VER  架构 $ARCH"
echo "[sign] 证书 $SIGN_CERT"
OUT="$ROOT/dist/store"
mkdir -p "$OUT"

SIGN_KEY="$SIGN_KEY" SIGN_CERT="$SIGN_CERT" BUNDLE="$BUNDLE" \
    bash "$ROOT/build/build_fpk.sh" "$VER" "$FPK_ARG" "$OUT" "$ARCH"

FPK="$OUT/Hindsight-${VER}-${ARCH}.fpk"
[ -f "$FPK" ] || { echo "[sign] 没生成 $FPK" >&2; exit 1; }

# 商店上架前的硬性检查
echo "[sign] —— 上架前自检 ——"
FAIL=0
check() { if eval "$2"; then echo "  ✅ $1"; else echo "  ❌ $1"; FAIL=1; fi; }

# 先把清单存下来再筛：`tar tzf | grep -q` 在 pipefail 下会因 SIGPIPE 把 tar 判成 141，
# 导致存在的文件被报成缺失。
LIST="$(tar tzf "$FPK" || true)"
MANTXT="$(tar xzf "$FPK" -O manifest 2>/dev/null || true)"

check "包内有 META-INF 签名"   "printf '%s\\n' \"\$LIST\" | grep -q '^META-INF/signature.json'"
check "包内有 developer.crt"   "printf '%s\\n' \"\$LIST\" | grep -q '^META-INF/developer.crt'"
check "包内有 checksums.json"  "printf '%s\\n' \"\$LIST\" | grep -q '^META-INF/checksums.json'"
check "manifest 含 checksum"   "printf '%s\\n' \"\$MANTXT\" | grep -q '^checksum'"
check "ICON.PNG 为 64x64"      "python3 -c \"import struct,sys,io,tarfile; t=tarfile.open('$FPK'); d=t.extractfile('ICON.PNG').read(); w,h=struct.unpack('>II',d[16:24]); sys.exit(0 if (w,h)==(64,64) else 1)\""
check "ICON 体积 <1024KB"      "python3 -c \"import sys,tarfile; t=tarfile.open('$FPK'); sys.exit(0 if t.getmember('ICON.PNG').size < 1048576 else 1)\""

if [ "$FAIL" != "0" ]; then
    echo "[sign] 自检未通过，不要提交这个包" >&2
    exit 1
fi

echo
echo "[sign] 可以提交的签名包："
echo "  $FPK"
echo "  $(numfmt --to=iec "$(stat -c %s "$FPK")")  sha256=$(sha256sum "$FPK" | cut -d' ' -f1)"
