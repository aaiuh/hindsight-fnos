# Hindsight 飞牛 fnOS 原生版

把 [Hindsight](https://github.com/hindsightai/hindsight)（Agent 长期记忆系统）封装成飞牛 fnOS 的**原生应用**：不依赖 Docker，以系统服务方式运行，支持飞牛「应用备份 / 恢复」。

给 AI Agent 用的长期记忆：把对话内容抽取成事实，建立语义索引、时间线、关系图，之后按语义检索召回。通过 **REST / MCP 接口**对外提供，任何支持 MCP 的 Agent 都能接。

> **社区适配版**，由 `aaiuh` 独立维护。与飞牛官方（fnOS）及 Hindsight 上游（Vectorize AI, Inc.）**无隶属、无授权、无背书关系**。上游为 MIT 许可，本项目在其基础上做 fnOS 打包适配。

---

## 一、功能

| 能力 | 说明 |
|---|---|
| 长期记忆 | 对话内容 → 事实抽取 → 语义索引，跨会话召回 |
| 语义检索 | 内置 onnx 模型（multilingual-e5-small），中英文可用，**不需要 GPU、不需要联网下载模型** |
| 重排 | 内置 flashrank，检索结果二次排序 |
| 存储 | 内置 PostgreSQL 18 + pgvector，数据全在本机 |
| 接口 | REST API（默认 `:8888`）+ MCP，供 Agent 调用 |
| 管理界面 | Web 控制台（默认 `:9999`）：浏览、搜索、维护记忆 |
| 备份恢复 | 接入飞牛应用备份，备份前自动停服务保证数据一致 |
| 离线运行 | 运行时随包分发，`HF_HUB_OFFLINE=1`，无遥测、无回传 |

---

## 二、环境要求

| 项 | 要求 |
|---|---|
| **系统** | fnOS **1.1.0 及以上** |
| **架构** | **x86_64** 与 **ARM64**（ARM 包尚未真机验证，见下） |
| **Node.js** | **20 及以上**（建议 22 / 24）。管理界面需要，**不随包携带**，请在应用中心先装 Node.js 应用 |
| **磁盘** | 安装包仅几十 KB；运行时约 680 MB，安装时自动下载；记忆数据另计 |
| **内存** | 建议 ≥ 2 GB 可用 |

> 没装 Node.js 也能安装使用：记忆服务与 REST/MCP 接口照常工作，只有管理界面会显示提示页。之后补装 Node.js，把本应用「停止」再「启动」即可生效，不用重装，数据不动。

### 架构支持

| 架构 | 状态 |
|---|---|
| **x86_64**（Intel / AMD） | 已验证：构建、安装、启动、控制台、备份恢复均实测通过 |
| **ARM64** | 构建流水线已支持（arm64 runner + 上游 aarch64 产物组装），**尚未在真实 ARM 设备上验证** |

ARM 侧没有实测数据的地方：模型加载耗时、常驻内存、嵌入式 PostgreSQL 在 ARM 上的表现，
以及控制台在该架构下的渲染。在 ARM 飞牛设备上试过的结果欢迎反馈到 Issues。

---

## 三、安装与初始化

### 安装

在飞牛应用中心搜索 **Hindsight 记忆库** 安装，或添加第三方源后安装。

安装包只有几十 KB，真正的运行时（约 680 MB，含官方管理控制台）在安装时自动下载校验。
管理界面所需的 Node.js **不在包内**，需自行在应用中心安装。

### 装完必做：配置大模型

**装完服务就会起来，但默认不抽取记忆。** Hindsight 靠大模型把内容拆成事实，需要一个 OpenAI 兼容接口：

编辑 `hindsight.env`（路径见「五、数据与目录」）：

```ini
HINDSIGHT_API_LLM_PROVIDER=openai        # 或 ollama / litellm 等
HINDSIGHT_API_LLM_BASE_URL=http://127.0.0.1:11434/v1
HINDSIGHT_API_LLM_MODEL=你的模型名
HINDSIGHT_API_LLM_API_KEY=
```

改完在应用中心「停止」→「启动」。本机 Ollama 最省事，也可指向任何 OpenAI 兼容网关。
不配也能用：此时只存不抽取，语义检索能力受限。

---

## 四、使用

### 管理界面

应用中心点「打开」，或直接访问 `http://<NAS 内网 IP>:9999`。

### 接口

| 用途 | 地址 |
|---|---|
| REST API | `http://<NAS 内网 IP>:8888` |
| 健康检查 | `GET http://<NAS 内网 IP>:8888/health` |
| MCP | 见控制台里的接入说明 |

### ⚠️ 网络暴露（重要）

本服务**不自带请求鉴权**（上游设计如此，定位为本机服务 / 可信反代之后）。

- **默认只监听 `127.0.0.1`**，仅本机可访问，这是安全默认值
- 若要让内网其他机器或 Agent 访问：

```ini
HINDSIGHT_API_HOST=0.0.0.0      # API 对外
HINDSIGHT_UI_HOST=0.0.0.0       # 控制台对外（仅当应用中心「打开」显示空白页时才需要）
```

- 改成 `0.0.0.0` 后，**同内网任何人都能读写你的记忆库**。请放在带鉴权的反向代理之后，或仅在完全可信的内网使用。

---

## 五、数据与目录

| 内容 | 位置 |
|---|---|
| 运行参数 | `$TRIM_PKGVAR/hindsight.env`（600，可能含模型 API Key） |
| 记忆数据 / 数据库 | `$TRIM_PKGVAR/.pg0/instances/hindsight/data`（权限已收紧） |
| 运行时 | `$TRIM_APPDEST/runtime`（约 680 MB，升级时保留） |
| 日志 | `$TRIM_PKGVAR/*.log` |

均位于飞牛应用持久目录，**升级 / 覆盖安装不丢数据**。

### 备份、恢复、卸载

- **备份**：应用中心「备份」会先停服务保证 PostgreSQL 数据一致，再打包
- **恢复**：恢复后自动修正目录属主与权限，再拉起服务
- **卸载**：**默认保留记忆数据**；彻底删除需在卸载向导中显式勾选

---

## 六、常见问题

**Q：应用中心「打开」是空白页 / 提示需要 Node.js**
管理界面需要 Node.js 20+。装好后「停止」再「启动」，不用重装。

**Q：服务起来了，但 AI 记不住东西**
没配大模型。见「三、装完必做」。默认 `HINDSIGHT_API_LLM_PROVIDER=none`，此时只存不抽取。

**Q：设了 `HINDSIGHT_API_HOST=0.0.0.0` 后，应用中心「打开」反而空白**
说明本机反代走的是网卡地址而非回环。改回 `127.0.0.1`，或单独设置 `HINDSIGHT_UI_HOST=0.0.0.0`（只让控制台对外）。

**Q：端口冲突 / 想换端口**
安装向导里可指定 API 端口（默认 8888）与控制台端口（默认 9999），须为 1–65535 的整数。装完再改就编辑 `hindsight.env` 的 `HINDSIGHT_API_PORT` / `HINDSIGHT_UI_PORT` 后重启应用。

**Q：日志在哪**
`$TRIM_PKGVAR/` 下的日志文件；应用中心详情页也能查看运行日志。

**Q：能跑在 ARM 飞牛上吗**
暂时不行，只有 x86_64 运行时（Python / onnxruntime / pgvector 预编译）。

**Q：会不会把数据传到外面**
不会。默认离线运行、模型随包、无遥测无回传。只有你配置的大模型接口会收到待抽取的文本——这是记忆抽取的必要步骤。

---

## 七、合规与声明

| 项 | 内容 |
|---|---|
| 上游 | [hindsightai/hindsight](https://github.com/hindsightai/hindsight)（原 `vectorize-io/hindsight`），MIT · Copyright (c) 2025 Vectorize AI, Inc. |
| 本仓库适配层 | `pkg/`、`build/`、`.github/` 为 MIT |
| 版权保留 | 上游版权声明与 MIT 全文随包分发（见包内 `LICENSE`） |
| 第三方组件 | 见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) |
| 与上游关系 | 社区适配，**非官方**，未获授权或背书；问题请提本仓库 Issues，不要打扰上游作者 |
| 与飞牛关系 | 第三方应用，非飞牛官方出品 |
| 数据与联网 | 见 [NOTICE.md](NOTICE.md)「数据与联网」 |
| 免责 | 使用风险自负；记忆数据请自行纳入备份策略 |

---

## 八、这个仓库是什么

| 目录 / 文件 | 作用 |
|---|---|
| `pkg/` | fpk 包内容：manifest、生命周期脚本、安装向导、控制台提示页 |
| `build/` | 组装运行时、打 fpk、登记版本 |
| `.github/workflows/build.yml` | 云端构建：取上游版本 → 装运行时 → 打 fpk → 冒烟测试 → 发 Release |
| `fnpack.json` | 单应用源索引（集合源由 [fnos-apps](https://github.com/aaiuh/fnos-apps) 汇总） |
| `NOTICE.md` | 完整声明：版权、与上游关系、数据与联网、免责 |
| `LICENSE` / `THIRD-PARTY-NOTICES.md` | MIT 全文与运行时内第三方组件许可 |
| `Hindsight/README.md` | 详细技术说明（技术形态、构建细节） |

构建全部在 GitHub Actions 完成，本机不需要环境：
- 打标签 `v*` → 正式构建 + 发布 Release + 更新索引
- PR → 只打包与冒烟测试，不发布
- 每周一自动比对上游新版本

```bash
# 本地打包（需 fnpack）
cd pkg && fnpack build
```

---

## 九、版本

跟随上游 `hindsight-api` 版本号，打包修订号追加在末尾（如 `1.3.0-2`）。变更记录见 [Releases](https://github.com/aaiuh/hindsight-fnos/releases)。
