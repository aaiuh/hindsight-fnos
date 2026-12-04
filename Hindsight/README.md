# 技术说明（开发者向）

面向要改代码、改构建、排查故障的人。安装、配置、常见问题见仓库根 [README](../README.md)。

---

## 一、技术形态

```
Python 3.12（python-build-standalone，随运行时包自带）
└── venv（可重定位，启动时按实际路径改写 shebang / .pth）
    ├── hindsight-api            官方 PyPI 包
    ├── 嵌入式 PostgreSQL 18     随包二进制，数据在 $TRIM_PKGVAR/.pg0
    ├── 语义嵌入 onnx            multilingual-e5-small（无需 torch）
    ├── 重排 flashrank           ms-marco-MiniLM-L-12-v2（ONNX）
    └── control-plane            官方管理控制台（取自上游镜像，原样使用）

Node.js（系统已装，不随包）── 仅用于运行 control-plane
```

**进程与端口**

| 组件 | 端口 | 说明 |
|---|---|---|
| hindsight-api | 8888 | REST + MCP，主服务 |
| control-plane（Node） | 9999 | 管理界面，由 `main` 拉起 |
| 依赖提示页 | 9999 | 未装 Node.js 时占位，由 `pkg/ui/serve.py` 提供 |

**目录**

| 内容 | 路径 |
|---|---|
| 程序（运行时） | `$TRIM_APPDEST/runtime` |
| 运行参数 | `$TRIM_PKGVAR/hindsight.env` |
| 数据 | `$TRIM_PKGVAR/.pg0/instances/hindsight/data` |
| 日志 | `$TRIM_PKGVAR/*.log` |

---

## 二、运行时是怎么组装的

`build/build_runtime.sh` 在 CI 的干净容器里产出一个压缩包，安装时下载解开：

1. 取 `python-build-standalone` 作为独立解释器（不依赖系统 Python）
2. 建 venv，装 `hindsight-api` 及依赖；embedded PostgreSQL 二进制一并放入
3. 预下载 onnx 模型（嵌入 + 重排）到包内，运行时设 `HF_HUB_OFFLINE=1`，**不再联网取模型**
4. 从上游 Docker 镜像里取出 control-plane 静态资源
5. 校验版本：镜像标签必须与要构建的版本一致；标签不存在时构建**直接失败**（不退回 `latest`，保证同版本可复现）

安装包本体只有几十 KB，运行时作为 Release 资源分发，`install_callback` 按
`gh-proxy.com` → `ghfast.top` → GitHub 直连 的顺序尝试下载。

---

## 三、生命周期脚本

| 脚本 | 时机 | 做什么 |
|---|---|---|
| `pkg/cmd/install_callback` | 安装 / 升级 | 校验端口、下载并校验运行时、写 `hindsight.env`、初始化数据目录 |
| `pkg/cmd/main` | 启停 | 起 `hindsight-api`，再按需拉起 control-plane；`--host` 取自 `HINDSIGHT_API_HOST`，默认 `127.0.0.1` |
| `pkg/cmd/upgrade_init` | 升级前 | 把现有运行时挪到数据目录暂存（升级会整体替换 `TRIM_APPDEST`，不挪走就得重下 680 MB） |
| `pkg/cmd/upgrade_callback` | 升级后 | 移回暂存的运行时，交给 `install_callback` 做版本校验；对仍为 `0.0.0.0` 的旧配置给安全提示 |
| `pkg/cmd/backup_callback` | 备份 | 停服务 → 打包 `.pg0/instances/hindsight` 与 `hindsight.env` → 重启服务（保证 PostgreSQL 一致） |
| `pkg/cmd/restore_callback` | 恢复后 | 写回数据、修正属主与权限，再拉起服务 |
| `pkg/cmd/uninstall_*` | 卸载 | 默认保留数据，按向导选项决定是否清理 |

**端口**：安装向导传入的 `ui_port` / `ui_web_port` 会先过 `validate_port()`（纯数字、1–65535），非法直接 `exit 1`。

---

## 四、构建与发布

全部在 GitHub Actions（`.github/workflows/build.yml`）完成，本机不需要环境。

| 文件 | 作用 |
|---|---|
| `build/build_runtime.sh` | 组装自带 python + venv + 模型 + 嵌入式 pg，压缩成运行时包 |
| `build/build_fpk.sh` | 打轻量 fpk（脚本 + 元数据），并给脚本补执行位 |
| `build/publish.py` | 把版本写进 `fnpack.json` |

**触发方式**

| 触发 | 行为 |
|---|---|
| 打标签 `v*` | 完整构建 → 发 Release → 更新索引 |
| PR → `main` | 只打包 + 冒烟测试，**跳过** Release 与索引提交（`if: github.event_name != 'pull_request'`） |
| 每周一 02:00（北京时间） | 比对 PyPI 上游版本，有新版就构建 |
| 手动 Run workflow | 可指定版本或强制重建 |

**流水线内的静态检查**：`bash -n` 全部生命周期脚本、`py_compile` 检查 `serve.py` 与 `publish.py`，装了 shellcheck 时一并跑。

**冒烟测试**：解包后模拟飞牛安装环境启动，确认 API 能起来、`/health` 可访问，才允许发布。

---

## 五、本地调试

```bash
cd pkg && fnpack build          # 打 fpk（需 fnpack）
bash -n pkg/cmd/* pkg/wizard/*  # 语法检查
python3 -m py_compile pkg/ui/serve.py build/publish.py
```

跑真实生命周期而不装机的办法：造一个假安装根（`TRIM_PKGVAR` / `TRIM_APPDEST` / `TRIM_PKGHOME`），
把 `pkg/` 拷进去，用假的 `hindsight-api` 捕获启动参数——能验证绑定地址、端口校验、备份联动等行为。

---

## 六、已知限制

| 限制 | 原因 |
|---|---|
| 仅 x86_64 | 运行时含预编译的 Python / onnxruntime / pgvector，未做 ARM 构建 |
| 服务无内置请求鉴权 | 上游设计定位为本机服务；默认只监听 `127.0.0.1`，放开需自行加反代鉴权 |
| 管理界面依赖外部 Node.js | 控制台是 Node 应用，为控制包体积未随包分发 |
| 无 GPU 加速 | onnx 走 CPU 推理，嵌入模型为轻量版 |
