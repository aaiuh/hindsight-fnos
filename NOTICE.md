# Hindsight 飞牛 fnOS 原生适配版

## 项目说明

本项目基于上游开源项目 **Hindsight**，仅做飞牛 fnOS 平台的**原生 FPK 打包与适配**。

- 应用核心业务代码、功能逻辑全部来自上游官方发布（直接安装 PyPI 上的官方包，未改动一行源码）
- 管理控制台（Control Plane）由上游对应 tag 的**源码**构建（`npm ci` + `next build`），仅以 `NEXT_PUBLIC_BASE_PATH` 指定网关前缀，**不修改任何源码**
- **不包含 Docker 封装**：本适配版以系统服务方式原生运行，自带 Python 与依赖，不需要 Docker
- 适配层新增的独立功能：飞牛官方「应用备份 / 恢复」联动（停库快照、恢复后拉起）；以及一个 Unix Socket 转发服务，把控制台接到飞牛统一网关 `/app/Hindsight`（控制台自身只监听回环）

## 运行依赖

| 依赖 | 是否随包分发 | 说明 |
|---|---|---|
| Python 3.12 | 随包 | 运行时自带，可重定位 |
| PostgreSQL 18 + pgvector | 随包 | 嵌入式，数据在应用数据目录 |
| 语义嵌入 / 重排模型 | 随包 | ONNX 格式，离线加载，无需 GPU |
| **Node.js（≥ 20）** | **不随包** | **仅管理控制台需要**。由依赖应用 `nodejs_v24` 提供，应用中心安装本应用时一并装好 |
| 大模型服务（OpenAI 兼容） | 不随包 | 用于事实抽取，地址与密钥由使用者自行配置；不配置也能启动并读写记忆，只是不抽取 |

依赖未就绪时：记忆服务与 REST/MCP 接口照常工作，管理界面显示「管理控制台未就绪」提示页；
装好 Node.js 后把本应用停止再启动即可，无需重装、数据不动。

本项目并非原创开发，仅为社区平台移植适配打包，免费开源、免费分发。

## 第三方组件许可

- 顶层声明见 `THIRD-PARTY-NOTICES.md`（主要组件）
- **完整清单由构建自动生成**，随运行时包分发：`THIRD-PARTY-NOTICES.generated.md`
  （覆盖全部 Python 组件与控制台 npm 组件）

## 上游官方仓库

| 项 | 内容 |
|---|---|
| 项目 | [hindsightai/hindsight](https://github.com/hindsightai/hindsight) |
| 协议 | MIT License |
| 版权 | Copyright (c) 2025 Vectorize AI, Inc. |

## 版权与开源声明

1. 本项目遵循上游 **MIT** 协议进行二次打包与分发，并按要求在仓库内附带上游完整版权与许可声明（见 [LICENSE](LICENSE)）。
2. Hindsight 本体的全部版权归 **Vectorize AI, Inc.** 所有。
3. 飞牛「应用备份 / 恢复」能力属于本适配层新增的独立脚本（`pkg/cmd/backup_callback`、`pkg/cmd/restore_callback` 与 `pkg/config/resource` 中的备份声明），不包含上游代码。
4. 适配版不篡改上游核心源码：运行时直接从 PyPI 安装官方发布包，升级时整体替换，不做代码级修改。
5. 适配脚本（含备份联动脚本）在本仓库完整开放，同样以 MIT 发布，便于飞牛社区查阅与部署。
6. 运行时包内包含第三方组件（Python 解释器、约 194 个 Python 依赖、PostgreSQL 与 pgvector、ONNX 嵌入与重排模型），各自遵循其原许可证，清单与获取方式见 [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)。

## 与上游的关系

本仓库由社区维护，**与 Vectorize AI, Inc. 及 upstream 团队无隶属、无授权、无背书关系**。
问题请提交到本仓库的 [Issues](https://github.com/aaiuh/hindsight-fnos/issues)，不要打扰上游。
若上游发布新版本，本仓库会自动跟进重新打包，不对上游功能做取舍。

## 数据与联网

- 记忆数据保存在本机应用数据目录（`/vol1/@appdata/Hindsight`），不上传到任何第三方服务。
- 事实抽取需要一个大模型服务，地址与密钥由使用者自行在 `hindsight.env` 中配置；数据流向以该服务提供方为准。
- 轻量包安装与升级时会从 GitHub Releases（或 gh-proxy / ghfast 镜像）下载约 700 MB 运行时；离线安装包自带运行时，安装全程不联网。
- 本适配层不包含任何统计、遥测或回传逻辑。

## 免责声明

本软件按「现状」分发，不提供任何明示或暗示的担保，包括但不限于适销性与特定用途适用性。
使用者自行承担部署与使用风险。**记忆库属于你的重要数据，请自行定期备份。**

## 关于分发

本项目免费公开分发，不收费、不提供任何形式的商业授权、不从中获取收益。

需要说明的是：上游代码依 MIT 协议本就允许商业使用，本声明**不构成对上游许可的额外限制**；
上面这句只是描述本项目自身的做法与立场。
