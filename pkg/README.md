# Hindsight 记忆库 · 飞牛 fnOS 原生版

给 AI Agent 用的**长期记忆系统**：把对话内容抽取成事实，建立语义索引、时间线、关系图，之后按语义检索召回。对外提供 REST 与 MCP 接口，任何支持 MCP 的 Agent 都能接。

本应用是**原生封装**，不依赖 Docker，随包自带运行时与模型，日常运行完全离线。

> 社区适配版，由 `aaiuh` 独立维护。与飞牛官方（fnOS）及上游 Vectorize AI, Inc. **无隶属、无授权、无背书关系**。

---

## 一、功能

- **长期记忆**：事实抽取 + 语义索引，跨会话召回
- **语义检索**：内置 onnx 模型（multilingual-e5-small），中英文可用，**无需 GPU、无需联网下载**
- **重排**：内置 flashrank 二次排序
- **存储**：嵌入式 PostgreSQL 18 + pgvector，数据全在本机
- **接口**：REST API（默认 8888）+ MCP
- **管理界面**：Web 控制台（默认 9999）
- **备份恢复**：接入飞牛应用备份，备份前自动停服务保证数据一致

---

## 二、环境要求

| 项 | 要求 |
|---|---|
| 系统 | fnOS ≥ 1.1.0 |
| 架构 | **x86_64** / **ARM64**（ARM 版尚未真机验证） |
| **Node.js** | **20 及以上（建议 22 / 24）** —— 管理界面必需，**不随包携带** |
| 磁盘 | 运行时约 680 MB（安装时下载），数据另计 |
| 内存 | 建议 ≥ 2 GB 可用 |
| 网络 | 仅安装时需访问 GitHub，日常运行离线 |

**没装 Node.js 也能用**：记忆服务、REST/MCP 接口、接口文档全部正常，只有管理界面显示提示页。之后补装 Node.js，把本应用「停止」再「启动」即可，不用重装，数据不动。

---

## 三、装完必做：配置大模型

**装完服务就会起来，但默认不抽取记忆。** Hindsight 靠大模型把内容拆成事实：

```ini
HINDSIGHT_API_LLM_PROVIDER=openai        # 或 ollama / litellm
HINDSIGHT_API_LLM_BASE_URL=http://127.0.0.1:11434/v1
HINDSIGHT_API_LLM_MODEL=qwen2.5:7b
HINDSIGHT_API_LLM_API_KEY=               # 本地服务一般留空
```

- 文件位置：`$TRIM_PKGVAR/hindsight.env`
- 改完在应用中心「停止」→「启动」
- 任何 OpenAI 兼容服务都行：Ollama、llama.cpp、vLLM、LM Studio、云 API
- 嵌入与重排模型随包内置，不需要额外下载

---

## 四、使用与安全

| 用途 | 地址 |
|---|---|
| 管理界面 | `http://<NAS 内网 IP>:9999`（应用中心点图标同效） |
| REST API | `http://<NAS 内网 IP>:8888` |
| 接口文档 | `http://<NAS 内网 IP>:8888/docs` |

### ⚠️ 本服务不自带请求鉴权

默认只监听 `127.0.0.1`，仅本机可访问。要让内网其他机器或 Agent 访问，需在 `hindsight.env` 里显式放开：

```ini
HINDSIGHT_API_HOST=0.0.0.0      # API 对外
HINDSIGHT_UI_HOST=0.0.0.0       # 控制台对外（仅当应用中心「打开」空白时才需要）
```

放开后**同内网任何人都能读写你的记忆库**。请放在带鉴权的反向代理之后，或仅在可信内网使用。

---

## 五、数据与备份

| 内容 | 位置 |
|---|---|
| 运行参数 | `$TRIM_PKGVAR/hindsight.env`（600，可能含 API Key） |
| 记忆数据 | `$TRIM_PKGVAR/.pg0/instances/hindsight/data` |
| 运行时 | `$TRIM_APPDEST/runtime` |
| 日志 | `$TRIM_PKGVAR/*.log` |

- **备份**：应用中心「创建备份」勾选本应用，会先停服务保证数据库一致再打包
- **恢复**：恢复后自动修正属主与权限，再拉起服务
- **卸载**：**默认保留记忆数据**，彻底删除需在卸载向导中显式勾选

---

## 六、常见问题

**管理界面空白 / 提示需要 Node.js** → 装 Node.js 20+ 后重启本应用。

**服务正常但记不住东西** → 没配大模型，见「三、装完必做」。

**改了 `HINDSIGHT_API_HOST=0.0.0.0` 后「打开」空白** → 本机反代走网卡地址，改回 `127.0.0.1`，或只设 `HINDSIGHT_UI_HOST=0.0.0.0`。

**端口冲突** → 安装向导可改（须 1–65535 整数）；装完再改编辑 `hindsight.env` 的 `HINDSIGHT_API_PORT` / `HINDSIGHT_UI_PORT` 后重启。

**ARM 飞牛能用吗** → 有 ARM64 包（应用中心按设备架构给对应包），但**尚未在真实 ARM 设备上验证**；x86_64 已实测通过。

**数据会外传吗** → 不会。默认离线、无遥测无回传；只有你自己配的大模型接口会收到待抽取文本。

---

## 七、授权与声明

| 内容 | 说明 |
|---|---|
| Hindsight 本体 | MIT · Copyright (c) 2025 Vectorize AI, Inc.，完整 MIT 文本随包分发（`LICENSE`） |
| 本适配层 | 同样以 MIT 发布（`pkg/`、`build/`、`.github/`） |
| 运行时第三方组件 | 各有其许可，清单见仓库 `THIRD-PARTY-NOTICES.md` |
| 完整声明 | 仓库 `NOTICE.md`（含免责、数据与联网说明、与上游关系） |

本项目为社区适配打包，与飞牛官方、Vectorize AI, Inc. 均无隶属、无授权、无背书关系。
问题请提交到 <https://github.com/aaiuh/hindsight-fnos/issues>，不要打扰上游作者。
