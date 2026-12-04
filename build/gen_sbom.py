#!/usr/bin/env python3
"""生成随包分发的第三方组件许可清单（SBOM）。

用法：
    gen_sbom.py --python-venv <venv 路径> [--node-modules <路径>]... [--out <文件>]

只读本地已安装产物，不联网。输出 Markdown：组件 / 版本 / 许可 / 上游地址。
许可来源优先级：License-Expression（PEP 639）→ License → Trove 分类器 → 包内 LICENSE 文件名推断。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from email import message_from_string

LICENSE_FILE_HINTS = (
    ("LICENSE-MIT", "MIT"),
    ("LICENSE.APACHE", "Apache-2.0"),
    ("LICENSE-APACHE", "Apache-2.0"),
    ("COPYING.LESSER", "LGPL"),
    ("COPYING", "GPL"),
    ("LICENSE.BSD", "BSD"),
    ("LICENSE", None),          # 名字太泛，不猜具体许可
)

CLASSIFIER_PREFIX = "License :: OSI Approved :: "


SPDX_HINTS = (
    "Apache-2.0", "MIT", "BSD-3-Clause", "BSD-2-Clause", "ISC", "MPL-2.0",
    "PSF-2.0", "LGPL-3.0", "LGPL-2.1", "GPL-3.0", "GPL-2.0", "0BSD",
    "Unlicense", "Zlib", "CC0-1.0", "MIT-0", "PSFL",
)

VARIANTS = {
    "apache software license": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache 2.0 license": "Apache-2.0",
    "mit license": "MIT",
    "bsd license": "BSD-3-Clause",
    "3-clause bsd": "BSD-3-Clause",
    "isc license": "ISC",
    "python software foundation license": "PSF-2.0",
    "the unlicense": "Unlicense",
}


def normalize(text: str) -> str:
    """把常见写法收敛成 SPDX 风格，长文本（整篇 MIT 全文）不当许可名。"""
    t = re.sub(r"\s+", " ", (text or "").strip())
    t = VARIANTS.get(t.lower(), t)
    if len(t) > 60:
        # 有些包把整篇协议塞进 License 字段：只提取能确定的 SPDX 标识
        found = [h for h in SPDX_HINTS if h in t]
        return found[0] if found else "见包内 LICENSE 文件"
    return t or "UNKNOWN"


def python_packages(venv: pathlib.Path) -> list[dict]:
    """遍历 venv 里所有 *.dist-info/METADATA。"""
    roots = sorted(venv.glob("lib/python*/site-packages")) + sorted(venv.glob("lib64/python*/site-packages"))
    out: dict[tuple[str, str], dict] = {}
    for root in roots:
        for dist in sorted(root.glob("*.dist-info")):
            meta_path = dist / "METADATA"
            if not meta_path.is_file():
                continue
            meta = message_from_string(meta_path.read_text(encoding="utf-8", errors="replace"))
            name = meta.get("Name") or dist.name.split("-")[0]
            version = meta.get("Version") or "?"
            lic = meta.get("License-Expression") or meta.get("License") or ""
            if not lic or lic.strip().upper() in {"UNKNOWN", ""}:
                for cls in meta.get_all("Classifier") or []:
                    if cls.startswith(CLASSIFIER_PREFIX):
                        lic = cls[len(CLASSIFIER_PREFIX):]
                        break
            if not lic:
                for fname, guess in LICENSE_FILE_HINTS:
                    if (dist / fname).exists() and guess:
                        lic = guess
                        break
            home = (meta.get("Home-page") or "").split("\n")[0]
            for key in ("Project-URL", "Project-URL"):
                for entry in meta.get_all(key) or []:
                    if "," in entry:
                        label, url = entry.split(",", 1)
                        if label.strip().lower() in {"homepage", "repository", "source", "home"}:
                            home = home or url.strip()
            out[(name.lower(), version)] = {
                "name": name, "version": version,
                "license": normalize(lic), "home": home.strip(),
            }
    return sorted(out.values(), key=lambda p: p["name"].lower())


def node_packages(node_modules: pathlib.Path, limit: pathlib.Path | None = None) -> list[dict]:
    """遍历 node_modules 里每个包的 package.json（不进入嵌套包，避免重复计数）。"""
    out: dict[tuple[str, str], dict] = {}
    if not node_modules.is_dir():
        return []
    candidates = list(node_modules.glob("*/package.json"))
    for scope in node_modules.glob("@*"):
        if scope.is_dir():
            candidates += list(scope.glob("*/package.json"))
    for pkg_json in sorted(candidates):
        try:
            data = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        name = data.get("name") or pkg_json.parent.name
        version = data.get("version") or "?"
        lic = data.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type") or ""
        if not lic:
            lics = data.get("licenses")
            if isinstance(lics, list):
                lic = " OR ".join(x.get("type", "") for x in lics if isinstance(x, dict))
        out[(name.lower(), version)] = {
            "name": name, "version": version,
            "license": normalize(lic if isinstance(lic, str) else ""),
            "home": (data.get("homepage") or "") if isinstance(data.get("homepage"), str) else "",
        }
    return sorted(out.values(), key=lambda p: p["name"].lower())


def render(py: list[dict], node: list[dict], meta: dict) -> str:
    def table(rows: list[dict]) -> list[str]:
        lines = ["| 组件 | 版本 | 许可 | 上游 |", "|---|---|---|---|"]
        for r in rows:
            home = r["home"] or "—"
            lines.append(f"| `{r['name']}` | {r['version']} | {r['license']} | {home} |")
        return lines

    def tally(rows: list[dict]) -> str:
        counts: dict[str, int] = {}
        for r in rows:
            counts[r["license"]] = counts.get(r["license"], 0) + 1
        items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        head = ", ".join(f"{k} × {v}" for k, v in items[:12])
        return head + (f" 等 {len(items)} 种" if len(items) > 12 else "")

    out = [
        "# 第三方组件许可清单（自动生成）",
        "",
        "> 本文件由 `build/gen_sbom.py` 在构建时自动生成，**请勿手工编辑**。",
        "> 覆盖随运行时包分发的全部 Python 组件与控制台 npm 组件；",
        "> 各组件遵循其原始许可证，本项目不对其做任何再许可。",
        "",
        f"- 构建版本：{meta.get('version', '?')}",
        f"- 目标架构：{meta.get('arch', '?')}",
        f"- Python 组件：{len(py)} 个（{tally(py)}）",
        f"- 控制台 npm 组件：{len(node)} 个（{tally(node)}）",
        "",
        "## Python 组件",
        "",
        *table(py),
        "",
        "## 控制台 npm 组件",
        "",
    ]
    out += table(node) if node else ["（本构建未包含控制台组件）"]
    out += [
        "",
        "## 未随包分发的依赖",
        "",
        "- **Node.js**：控制台运行所需，由用户在飞牛应用中心自行安装，随系统许可。",
        "- **模型权重**：`multilingual-e5-small`（MIT，intfloat）、`ms-marco-MiniLM-L-12-v2`（Apache-2.0，prithivida/flashrank），随运行时包分发。",
        "",
    ]
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-venv", required=True)
    ap.add_argument("--node-modules", action="append", default=[])
    ap.add_argument("--out", required=True)
    ap.add_argument("--version", default="?")
    ap.add_argument("--arch", default="?")
    args = ap.parse_args()

    py = python_packages(pathlib.Path(args.python_venv))
    node: list[dict] = []
    merged: dict[tuple[str, str], dict] = {}
    for nm in args.node_modules:
        for pkg in node_packages(pathlib.Path(nm)):
            merged[(pkg["name"].lower(), pkg["version"])] = pkg
    node = sorted(merged.values(), key=lambda p: p["name"].lower())

    text = render(py, node, {"version": args.version, "arch": args.arch})
    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"[sbom] {out}  python={len(py)} node={len(node)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
