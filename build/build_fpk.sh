#!/bin/bash
### 打 fpk（默认轻量包：只有脚本与元数据，运行时由 install_callback 下载；
### BUNDLE=1 打离线包：把运行时 tar.zst 一起放进 app/runtime.tar.zst，安装全程不联网）
###
### 用法：build_fpk.sh <version> <运行时 tar.zst 或 .meta> <输出目录> [arch]
###
### 环境变量：
###   ARCH=x86|arm        目标架构（默认 x86）
###   BUNDLE=1            打离线包（必须给运行时 tar.zst 本体，不能只给 .meta）
###   FNPACK=<路径>       fnpack 可执行文件（默认从 PATH 找）
###   SIGN_KEY=<私钥路径> 提供时打签名包（商店提交用）
###   SIGN_CERT=<证书路径> 与 SIGN_KEY 配套
###   不给 SIGN_KEY → fnpack --nosign（自建源分发用，商店不接受）
set -euo pipefail

VER="${1:?用法: build_fpk.sh <version> <runtime.tar.zst|runtime.meta> <outdir> [arch]}"
RUNTIME_ARG="${2:?缺少运行时包或其 meta}"
OUT="${3:?缺少输出目录}"
ARCH="${4:-${ARCH:-x86}}"
case "$ARCH" in
    x86|arm) ;;
    *) echo "未知 ARCH: $ARCH（只支持 x86 / arm）" >&2; exit 1 ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/pkg"
OUT="$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")"
mkdir -p "$OUT"

# ── 运行时信息：可给 tar，也可只给 .meta（本地重打签名包不必带 700MB）──
if [ "${RUNTIME_ARG##*.}" = "meta" ] && [ -f "$RUNTIME_ARG" ]; then
    META="$RUNTIME_ARG"
    # runtime-1.3.1-5.meta → hindsight-runtime-1.3.1-5.tar.zst
    RUNTIME_FILE="hindsight-runtime-$(basename "$META" .meta | sed 's/^runtime-//').tar.zst"
elif [ -f "$RUNTIME_ARG" ]; then
    RUNTIME_FILE="$(basename "$RUNTIME_ARG")"
    RUNTIME_RAW="${RUNTIME_FILE#hindsight-runtime-}"; RUNTIME_RAW="${RUNTIME_RAW%.tar.zst}"
    META="$(dirname "$RUNTIME_ARG")/runtime-${RUNTIME_RAW}.meta"
else
    echo "运行时包或 meta 不存在: $RUNTIME_ARG" >&2; exit 1
fi
[ -f "$META" ] || { echo "缺少运行时 meta: $META" >&2; exit 1; }

SHA=$(grep '^sha256=' "$META" | cut -d= -f2)
SIZE=$(grep '^size=' "$META" | cut -d= -f2)
RUNTIME_VER="$(basename "$META" .meta)"; RUNTIME_VER="${RUNTIME_VER#runtime-}"
# 只去掉架构后缀，**必须保留修订号**（runtime-1.3.1-8-arm → 1.3.1-8）。
# 归一化会命中 install_callback 的「版本匹配就跳过下载」，导致同上游版本内升级
# 不重下运行时、控制台留在旧产物上。
RUNTIME_VER="${RUNTIME_VER%-arm}"; RUNTIME_VER="${RUNTIME_VER%-x86}"
RUNTIME_TAG="$VER"
echo "[fpk] 运行时 $(numfmt --to=iec "$SIZE")  sha256=${SHA:0:16}…"
echo "[fpk]       文件 $RUNTIME_FILE  复用标记 $RUNTIME_VER  下载 tag v$RUNTIME_TAG  架构 $ARCH"

# ── 字节码守卫：本地 py_compile / import 会在 pkg/ 下留 __pycache__ ──────────
# 打进去后换一个 Python 版本运行就会加载过期字节码（CI 有同样的守卫，
# 但签名包是在本机打的，必须在这里拦住）。
if find "$PKG" \( -name '__pycache__' -o -name '*.pyc' \) | grep -q .; then
    echo "[fpk] 错误：待打包内容含字节码缓存，先清理：" >&2
    find "$PKG" \( -name '__pycache__' -o -name '*.pyc' \) >&2
    echo "[fpk] 处理：find pkg -name __pycache__ -prune -exec rm -rf {} +" >&2
    exit 1
fi

# ── fnpack ──────────────────────────────────────────────────────────
if [ -n "${FNPACK:-}" ]; then
    # 显式传入时先报告实际检查的路径，避免"找不到 fnpack"却不知道查了哪儿
    [ -x "$FNPACK" ] || {
        echo "[fpk] FNPACK 指向的文件不存在或不可执行：$FNPACK" >&2
        echo "[fpk] 检查：ls -l \"$FNPACK\"；下载见 developer.fnnas.com/docs/cli/fnpack" >&2
        exit 1
    }
else
    FNPACK="$(command -v fnpack || true)"
fi
if [ -z "$FNPACK" ] || [ ! -x "$FNPACK" ]; then
    # 提示里不写带协议头的地址：CI 会扫描 build/ 下的分发地址。
    echo "找不到 fnpack。请在 developer.fnnas.com/docs/cli/fnpack 下载对应平台版本，" >&2
    echo "或执行：fnpack 1.3.4 的 linux-amd64 / linux-arm 二进制放到 PATH 里。" >&2
    exit 1
fi

# ── 组装 fnpack 项目（app/ 打成 app.tgz，安装后展开到 TRIM_APPDEST）──
STAGE="$OUT/.stage-$$"
trap 'rm -rf "$STAGE"' EXIT
rm -rf "$STAGE"; mkdir -p "$STAGE/app"

cp -a "$PKG/cmd" "$PKG/config" "$PKG/wizard" "$STAGE/"
chmod +x "$STAGE/cmd/"*
cp "$PKG/manifest" "$STAGE/manifest"
cp "$PKG/ICON.PNG" "$PKG/ICON_256.PNG" "$STAGE/"

cp -a "$PKG/ui" "$STAGE/app/ui"
cp -a "$PKG/defaults" "$STAGE/app/defaults"

# 离线包：运行时 tar.zst 随 app.tgz 解到 target 目录，install_callback 见到它就跳过下载
if [ "${BUNDLE:-0}" = "1" ]; then
    if [ "${RUNTIME_ARG##*.}" = "meta" ] || [ ! -f "$RUNTIME_ARG" ]; then
        echo "[fpk] BUNDLE=1 需要运行时 tar.zst 本体（$RUNTIME_ARG 只是 meta），离线包没法只带 meta" >&2
        exit 1
    fi
    cp "$RUNTIME_ARG" "$STAGE/app/runtime.tar.zst"
    echo "[fpk] 离线包：附带运行时 $(numfmt --to=iec "$(stat -c %s "$RUNTIME_ARG")")"
fi

# LICENSE 放包根（fnpack 只认根上这个已知文件名，与官方示例目录结构一致）；
# NOTICE / THIRD-PARTY 是给用户看的声明文本，随 app/ 装到 target 目录。
[ -f "$ROOT/LICENSE" ] && cp "$ROOT/LICENSE" "$STAGE/"
for f in NOTICE.md THIRD-PARTY-NOTICES.md; do
    [ -f "$ROOT/$f" ] && cp "$ROOT/$f" "$STAGE/app/"
done

cat > "$STAGE/app/INSTALL-NOTES.txt" <<'EOS'
Hindsight 飞牛原生版
====================

【架构】

  本包为 ARCHPLACEHOLDER 架构（x86 = Intel/AMD，arm = ARM64 设备）。
  请确认与 NAS 架构一致。

【依赖】

  管理控制台依赖 Node.js 20 及以上。本包已在 manifest 声明依赖应用
  nodejs_v24，应用中心安装本应用时会一并装好，无需手动处理。
  万一依赖未就绪：记忆服务与 REST/MCP 接口照常工作，只有管理界面会显示
  「管理控制台未就绪」提示页；把 Node.js 装好后「停止」再「启动」即可，
  不用重装、数据不动。

程序运行时约 1.9 GB（自带 Python、语义模型、嵌入式 PostgreSQL 与官方管理控制台），
安装时由 install_callback 从下载源拉取到本目录的 runtime/。

访问入口   桌面图标 / 应用中心「打开」（/app/Hindsight/dashboard，经飞牛登录校验）
接口文档   http://127.0.0.1:8888/docs   ← 只绑回环，外网/局域网访问需先在
           hindsight.env 里设 HINDSIGHT_API_HOST=0.0.0.0（本服务无内置鉴权，慎用）

数据目录   应用数据目录（安装时选定的存储空间，形如 /volN/@appdata/Hindsight）
  .pg0/instances/hindsight/   记忆库本体（PostgreSQL 数据）
  .pg0/installation           指向包内 pg 二进制（启动时自动重建软链）
  tmp/                        重排模型运行副本
  hindsight.env               LLM 地址、端口等运行参数

备份：「应用中心 → 创建备份」勾选本应用。
备份前会自动停服务，保证 PostgreSQL 数据一致。
EOS
sed -i "s|ARCHPLACEHOLDER|$ARCH|g" "$STAGE/app/INSTALL-NOTES.txt"
if [ "${BUNDLE:-0}" = "1" ]; then
    sed -i 's|安装时由 install_callback 从下载源拉取到本目录的 runtime/。|本包为离线包，已自带运行时压缩包，安装时直接解压到本目录的 runtime/，全程不联网。|' \
        "$STAGE/app/INSTALL-NOTES.txt"
fi

# ── 占位符替换 ──────────────────────────────────────────────────────
sed -i "s|__VERSION__|$VER|g"               "$STAGE/manifest"
sed -i "s|^platform=.*|platform=\"$ARCH\"|" "$STAGE/manifest"
sed -i "s|__VERSION__|$VER|g"               "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_FILE__|$RUNTIME_FILE|g" "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_VER__|$RUNTIME_VER|g"   "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_TAG__|$RUNTIME_TAG|g"   "$STAGE/cmd/install_callback"
sed -i "s|__SHA256__|$SHA|g"                "$STAGE/cmd/install_callback"
sed -i "s|__SIZE__|$SIZE|g"                 "$STAGE/cmd/install_callback"

grep -q "__SHA256__" "$STAGE/cmd/install_callback" && { echo "占位符未替换" >&2; exit 1; }
grep -q "__VERSION__" "$STAGE/manifest" && { echo "manifest 版本占位未替换" >&2; exit 1; }

# ── 打包（fnpack 负责 app.tgz、checksum、签名）────────────────────
cd "$STAGE"
if [ -n "${SIGN_KEY:-}" ] && [ -n "${SIGN_CERT:-}" ]; then
    echo "[fpk] 签名打包（证书 $(basename "$SIGN_CERT")）"
    "$FNPACK" build --key "$SIGN_KEY" --cert "$SIGN_CERT" >/dev/null 2>&1 || {
        echo "[fpk] 签名失败，原始输出：" >&2
        "$FNPACK" build --key "$SIGN_KEY" --cert "$SIGN_CERT" >&2 || true
        exit 1
    }
    SIGNED=1
else
    echo "[fpk] 无签名打包（--nosign）：自建源可用；商店提交必须签名"
    "$FNPACK" build --nosign >/dev/null 2>&1 || {
        echo "[fpk] 打包失败，原始输出：" >&2
        "$FNPACK" build --nosign >&2 || true
        exit 1
    }
    SIGNED=0
fi

BUILT="$(ls -1t ./*.fpk 2>/dev/null | head -1)"
[ -n "$BUILT" ] || { echo "fnpack 没有产出 fpk" >&2; exit 1; }

FPK="$OUT/Hindsight-${VER}-${ARCH}.fpk"
cp -f "$STAGE/$BUILT" "$FPK"
cd "$ROOT"

if [ "$SIGNED" = "1" ]; then
    # 先取清单再筛：`tar tzf | grep -q` 在 pipefail 下会因 SIGPIPE 把 tar 判成 141，
    # 于是明明有签名也报「标称已签名但包内没有 META-INF」（与 sign_store 同源）
    FPK_LIST="$(tar tzf "$FPK" || true)"
    if printf '%s\n' "$FPK_LIST" | grep -q "^META-INF/"; then
        echo "[fpk] 包内已含 META-INF 签名"
    else
        echo "[fpk] 警告：标称已签名但包内没有 META-INF" >&2
    fi
fi

echo "[fpk] 产物 $FPK  （$( [ "$SIGNED" = 1 ] && echo 已签名 || echo 未签名 )）"
echo "[fpk]   $(numfmt --to=iec "$(stat -c %s "$FPK")")  sha256=$(sha256sum "$FPK" | cut -d' ' -f1)"
echo "[fpk] 顶层内容："
# 注意：set -o pipefail 下 `tar | head` 会因 SIGPIPE 让整个脚本以 141 退出（看似失败）。
FPK_LIST="$(tar tzf "$FPK" 2>/dev/null || true)"
printf '%s\n' "$FPK_LIST" | sed -n '1,8p' | sed 's/^/    /'
if printf '%s\n' "$FPK_LIST" | grep -q "^META-INF/"; then
    echo "    （含 META-INF 签名文件）"
fi
