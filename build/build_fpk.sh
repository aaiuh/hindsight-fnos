#!/bin/bash
### 打 fpk（轻量包：只有脚本与元数据，运行时由 install_callback 下载）
### 用法：build_fpk.sh <version> <运行时 tar.zst> <输出目录>
set -euo pipefail

VER="${1:?用法: build_fpk.sh <version> <runtime.tar.zst> <outdir> [arch]}"
RUNTIME_TAR="${2:?缺少运行时包}"
OUT="${3:?缺少输出目录}"
# ARCH: x86 | arm，必须与运行时包架构一致
ARCH="${4:-${ARCH:-x86}}"
case "$ARCH" in
    x86|arm) ;;
    *) echo "未知 ARCH: $ARCH（只支持 x86 / arm）" >&2; exit 1 ;;
esac

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PKG="$ROOT/pkg"
OUT="$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")"
mkdir -p "$OUT"

[ -f "$RUNTIME_TAR" ] || { echo "运行时包不存在: $RUNTIME_TAR" >&2; exit 1; }
# runtime 有三个概念必须分开，否则用户每次升级都要重下 630 MB：
#   RUNTIME_FILE 真实资产名（hindsight-runtime-1.0.0-18.tar.zst），只用于拼下载地址；
#   RUNTIME_VER  归一化到上游版本（1.0.0），install_callback 用它判断本地运行时能否复用；
#   RUNTIME_TAG  资产所在 Release（v1.0.0-18 = 本次包版本）。
RUNTIME_FILE="$(basename "$RUNTIME_TAR")"
RUNTIME_RAW="${RUNTIME_FILE#hindsight-runtime-}"; RUNTIME_RAW="${RUNTIME_RAW%.tar.zst}"
META="$(dirname "$RUNTIME_TAR")/runtime-${RUNTIME_RAW}.meta"
SHA=$(grep '^sha256=' "$META" | cut -d= -f2)
SIZE=$(grep '^size=' "$META" | cut -d= -f2)
RUNTIME_VER="${RUNTIME_RAW%%-*}"
RUNTIME_TAG="$VER"
echo "[fpk] 运行时 $(numfmt --to=iec "$SIZE") sha256=$SHA"
echo "[fpk]       文件 $RUNTIME_FILE  复用标记 $RUNTIME_VER  下载 tag v$RUNTIME_TAG"

# 用临时副本打，避免把替换过的占位符留在仓库里
STAGE="$OUT/.stage-$$"
rm -rf "$STAGE"
cp -a "$PKG" "$STAGE"
trap 'rm -rf "$STAGE"' EXIT

sed -i "s|__VERSION__|$VER|g"        "$STAGE/manifest"
sed -i "s|^platform=.*|platform=\"$ARCH\"|" "$STAGE/manifest"
sed -i "s|__VERSION__|$VER|g"        "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_FILE__|$RUNTIME_FILE|g" "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_VER__|$RUNTIME_VER|g" "$STAGE/cmd/install_callback"
sed -i "s|__RUNTIME_TAG__|$RUNTIME_TAG|g" "$STAGE/cmd/install_callback"
sed -i "s|__SHA256__|$SHA|g"         "$STAGE/cmd/install_callback"
sed -i "s|__SIZE__|$SIZE|g"          "$STAGE/cmd/install_callback"
chmod +x "$STAGE/cmd/"*

grep -q "__SHA256__" "$STAGE/cmd/install_callback" && { echo "占位符未替换" >&2; exit 1; }

# app.tgz：安装说明 + 默认参数 + 许可证与声明 + 桌面入口 ui/
APP="$OUT/.app-$$"
rm -rf "$APP"; mkdir -p "$APP/defaults"
cp "$PKG/defaults/hindsight.env" "$APP/defaults/" 2>/dev/null || true
for f in LICENSE NOTICE.md THIRD-PARTY-NOTICES.md; do
    [ -f "$ROOT/$f" ] && cp "$ROOT/$f" "$APP/"
done
# 桌面入口：manifest 里的 desktop_uidir 指向这里，缺了会被判「安装包异常」
if [ -d "$PKG/ui" ]; then
    cp -a "$PKG/ui" "$APP/ui"
fi
cat > "$APP/INSTALL-NOTES.txt" <<'EOS'
Hindsight 飞牛原生版
====================

【架构】

  本包为 ARCHPLACEHOLDER 架构（x86 = Intel/AMD，arm = ARM64 设备）。
  请确认与 NAS 架构一致。

【安装前请先确认依赖】

  管理界面需要 Node.js 20 及以上（建议 22 / 24），本应用不随包携带。
  请在应用中心先安装 Node.js 应用；已安装的会被直接复用。
  未安装也能正常使用：记忆服务与 REST/MCP 接口照常工作，
  只有管理界面会显示「需要 Node.js」提示页。
  之后补装 Node.js，把本应用「停止」再「启动」即可生效，不用重装、数据不动。

程序运行时约 1.9 GB（自带 Python、语义模型、嵌入式 PostgreSQL 与官方管理控制台），
安装时由 install_callback 从下载源拉取到本目录的 runtime/。

管理界面   http://<NAS地址>:9999   也可从应用中心图标进入
接口文档   http://<NAS地址>:8888/docs

数据目录 /vol1/@appdata/Hindsight
  .pg0/instances/hindsight/   记忆库本体（PostgreSQL 数据）
  .pg0/installation           指向包内 pg 二进制（启动时自动重建软链）
  tmp/                        重排模型运行副本
  hindsight.env               LLM 地址、端口等运行参数

备份：「应用中心 → 创建备份」勾选本应用。
备份前会自动停服务，保证 PostgreSQL 数据一致。
EOS
sed -i "s|ARCHPLACEHOLDER|$ARCH|g" "$APP/INSTALL-NOTES.txt"
( cd "$APP" && tar -czf "$STAGE/app.tgz" * )
rm -rf "$APP"

# fnOS 校验：manifest 的 checksum 必须是 app.tgz 的 md5，否则安装报 10111
TGZ_MD5=$(md5sum "$STAGE/app.tgz" | awk '{print $1}')
if grep -q '^checksum' "$STAGE/manifest"; then
    sed -i "s|^checksum=.*|checksum=\"${TGZ_MD5}\"|" "$STAGE/manifest"
else
    printf 'checksum="%s"\n' "$TGZ_MD5" >> "$STAGE/manifest"
fi
echo "[fpk] app.tgz md5=$TGZ_MD5"

FPK="$OUT/Hindsight-${VER}-${ARCH}.fpk"
rm -f "$FPK"
# 必须是 gzip 压缩的 tar：所有能装成功的 fpk 开头都是 1f 8b。
# 未压缩的纯 tar 会被应用中心判成 10111（ErrCodePackageException）。
( cd "$STAGE" && tar --owner=0 --group=0 -czf "$FPK" \
    manifest ICON.PNG ICON_256.PNG app.tgz cmd config defaults wizard )

FPK_SHA=$(sha256sum "$FPK" | awk '{print $1}')
echo "[fpk] 产物 $FPK"
echo "[fpk]   $(numfmt --to=iec "$(stat -c %s "$FPK")")  sha256=$FPK_SHA"
tar -tf "$FPK" | sed 's/^/    /'
