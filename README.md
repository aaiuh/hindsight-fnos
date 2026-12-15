# Hindsight 记忆库 · 飞牛 fnOS 原生版

把上游开源项目 [Hindsight](https://github.com/hindsightai/hindsight) 打包成飞牛 fnOS 原生应用（`.fpk`），
**不依赖 Docker**：自带 Python 运行时、嵌入式 PostgreSQL、ONNX 语义嵌入与重排模型，日常运行完全离线。

> 社区适配版，由 `aaiuh` 独立维护。与飞牛官方（fnOS）及上游 Hindsight **无隶属、无授权、无背书关系**。
> 应用核心逻辑全部来自上游官方发布，本仓库只含平台适配与打包脚本。

## 功能

- 把对话内容抽取成事实，建立语义索引、时间线、关系图，按语义检索召回
- 对外提供 REST 与 MCP 接口，任何支持 MCP 的 Agent 都能接入
- 官方管理控制台，经飞牛统一网关打开（复用 NAS 登录态）
- 支持飞牛「应用备份 / 恢复」，备份前自动停库保证数据一致

## 环境要求

| 项 | 要求 |
|---|---|
| 系统 | fnOS 1.2.1200 及以上 |
| 架构 | **x86_64**（已验证）；ARM64 有包但**尚未在真机验证** |
| Node.js | 20 以上，由依赖应用 `nodejs_v24` 提供（安装时自动装好） |
| 磁盘 | 轻量包几十 KB，运行时约 1.9 GB 安装时自动下载；离线包约 700 MB，自带运行时 |
| 内存 | 建议 ≥ 2 GB 可用 |

未配置大模型也能启动与读写记忆，只是不抽取事实。

## 安装

在飞牛应用中心搜索安装，或「本地安装」选择 `Hindsight-<版本>-<架构>.fpk`。

- `Hindsight-<版本>-<架构>.fpk`：轻量包，安装时下载运行时（需要能访问 GitHub / 镜像源）。
- `Hindsight-<版本>-<架构>-offline.fpk`：离线包，自带运行时，**安装全程不联网**（适合离线 NAS 或不想等下载时）。

安装后服务自动启动，桌面图标 / 应用中心「打开」进入管理控制台：

```
桌面入口：/app/Hindsight/dashboard
接口文档：http://127.0.0.1:8888/docs      （默认只绑回环）
```

## 配置

运行参数在应用数据目录的 `hindsight.env`（安装后生成），改完「停止 → 启动」生效。

| 变量 | 说明 |
|---|---|
| `HINDSIGHT_API_LLM_PROVIDER` | `none`（默认，不抽取）/ `openai` / `ollama` / `litellm` 等 |
| `HINDSIGHT_API_LLM_BASE_URL` `MODEL` `API_KEY` | 大模型接入参数 |
| `HINDSIGHT_API_HOST` | 默认 `127.0.0.1`，服务无内置鉴权，改成 `0.0.0.0` 等于对局域网开放 |
| `HINDSIGHT_GATEWAY_WRITE` | `admin`（默认，普通用户只读）/ `any` |
| `HINDSIGHT_API_KB_EMBEDDINGS_PROVIDER` | 默认 `text`，复用记忆库的本地 ONNX 嵌入 |

## 从源码构建

```bash
# 1. 组装运行时（需要 node ≥ 20、uv；会下载模型并初始化嵌入式 PostgreSQL）
PIP_VER=1.3.1 ARCH=x86 bash build/build_runtime.sh 1.3.1-1 dist

# 2. 打 fpk（--nosign 用于自建源；商店提交需签名）
FNPACK=fnpack bash build/build_fpk.sh 1.3.1-1 dist/runtime-1.3.1.meta dist/store x86

# 2b. 打离线包（自带运行时，安装不联网；必须给运行时 tar.zst 本体）
BUNDLE=1 FNPACK=fnpack bash build/build_fpk.sh 1.3.1-1 dist/hindsight-runtime-1.3.1-1.tar.zst dist/offline x86

# 3. 签名（商店提交）
SIGN_KEY=./developer.key SIGN_CERT=./developer.crt FNPACK=fnpack \
  bash scripts/sign_store.sh 1.3.1-1 x86
```

版本号 = 上游 `hindsight-api` 版本 + 打包修订号（`1.3.1-1`）：上游升级换基础版本号，只改适配层时递增修订号。
CI 每周检查一次上游新版本，有新版自动构建双架构包并更新 `fnpack.json`（集合源索引）。

## 目录

```
pkg/      应用本体（manifest、生命周期脚本、入口配置、网关适配器、默认配置）
build/    运行时组装、打 fpk、索引登记、SBOM 生成
scripts/  本地签名
```

## 许可与声明

- 本仓库适配层：MIT，见 [LICENSE](LICENSE)
- 归属、免责、数据与联网说明：[NOTICE.md](NOTICE.md)
- 第三方组件许可：[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)（完整清单由构建生成，随运行时分发）

问题请提本仓库 [Issues](https://github.com/aaiuh/hindsight-fnos/issues)，不要打扰上游作者。
