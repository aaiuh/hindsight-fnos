#!/usr/bin/env python3
"""把一次构建产物登记进 fnpack.json（FnDepot 外部源 V2 格式）

用法：publish.py <version> <fpk 文件> [--arch x86|arm] [--base <下载前缀>]

同一版本可能分两次登记（x86 / arm 各一次）：已存在的 packages 会被保留，
只覆盖本次登记的架构，避免后一次把前一次抹掉。
"""
import datetime
import hashlib
import json
import os
import sys

KEEP_VERSIONS = 10

CHANGELOG = (
    "跟随上游 Hindsight {ver}。安装包自带运行时，安装全程不联网；原生运行，不依赖 Docker；"
    "内置 PostgreSQL 与向量检索，onnx 语义嵌入 + flashrank 重排；"
    "含官方管理控制台（依赖应用 nodejs_v24，安装时自动装好）；"
    "支持飞牛应用备份与恢复。架构：{arches}。"
)


def manifest_field(key: str, default: str = "") -> str:
    """从 pkg/manifest 读字段，避免索引与包本体声明不一致。"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pkg", "manifest")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith(key) and "=" in line:
                    return line.split("=", 1)[1].strip().strip('"') or default
    except OSError:
        pass
    return default


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    ver = sys.argv[1]
    fpk = sys.argv[2]
    base = f"https://github.com/aaiuh/hindsight-fnos/releases/download/v{ver}"
    if "--base" in sys.argv:
        base = sys.argv[sys.argv.index("--base") + 1].rstrip("/")

    arch = "x86"
    if "--arch" in sys.argv:
        arch = sys.argv[sys.argv.index("--arch") + 1]
    if arch not in ("x86", "arm", "all"):
        print(f"[publish] 未知架构: {arch}", file=sys.stderr)
        return 2

    with open(fpk, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    size = os.path.getsize(fpk)

    with open("fnpack.json", encoding="utf-8") as fh:
        doc = json.load(fh)

    # FnDepot 强制要求字符串 "2"，写成数字会直接同步失败
    doc["schema_version"] = "2"

    app = doc["apps"]["Hindsight"]
    releases = app.setdefault("releases", {})
    entry = releases.setdefault(ver, {})
    packages = entry.setdefault("packages", {})
    packages[arch] = {
        "download_url": f"{base}/Hindsight-{ver}-{arch}.fpk",
        "sha256": sha,
        "size": size,
    }
    entry["updated_at"] = datetime.date.today().isoformat()
    # 从 manifest 取，写死过 1.1.0 而 manifest 是 1.2.1200 —— 自建源会放行不兼容系统
    entry["os_min_version"] = manifest_field("os_min_version", "1.1.0")
    entry["changelog"] = CHANGELOG.format(ver=ver, arches=" / ".join(sorted(packages)))

    # 按版本号排序，只留最近的若干个
    def key(v: str):
        parts = []
        for p in v.replace("-", ".").split("."):
            parts.append(int(p) if p.isdigit() else 0)
        return parts

    ordered = sorted(releases, key=key, reverse=True)
    for old in ordered[KEEP_VERSIONS:]:
        del releases[old]

    with open("fnpack.json", "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    print(f"[publish] {ver} [{arch}] -> {base}/Hindsight-{ver}-{arch}.fpk")
    print(f"[publish]   sha256={sha}  size={size} ({size / 1048576:.1f} MB)")
    print(f"[publish]   该版本架构：{', '.join(sorted(packages))}")
    print(f"[publish]   已登记版本：{', '.join(sorted(releases, key=key, reverse=True))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
