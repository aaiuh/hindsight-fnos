# 商店签名包制作说明

这个套装用于**本地签名**：私钥只在你自己的机器上，不经过 GitHub、不进 CI。

## 一、准备（只做一次）

```bash
mkdir -p ~/bin
curl -sSL -o ~/bin/fnpack https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64
chmod +x ~/bin/fnpack

# 导入证书（可选：脚本里也会显式传 --key/--cert）
~/bin/fnpack cert import -key ~/fnos-sign/developer.key -crt ~/fnos-sign/developer.crt
~/bin/fnpack cert status
```

## 二、解包

```bash
mkdir -p ~/fnos-sign/kit
tar xzf hindsight-sign-kit-<版本>.tar.gz -C ~/fnos-sign/kit
cd ~/fnos-sign/kit
```

## 三、签名打包

```bash
SIGN_KEY=~/fnos-sign/developer.key \
SIGN_CERT=~/fnos-sign/developer.crt \
FNPACK=~/bin/fnpack \
bash scripts/sign_store.sh <版本> x86
```

`<版本>` 例如 `1.3.1-5`。arm 包换成 `arm`（前提是该版本的 arm 包已在 Releases 里）。

脚本会：

1. 从 GitHub Release 下载 `runtime-<版本>.meta`（一百多字节，不是 739MB）
2. 组装 fnpack 项目 → `fnpack build --key --cert`
3. **自检四项**：`META-INF/signature.json`、`META-INF/developer.crt`、`manifest` 的 `checksum`、图标 64×64 且 <1024KB
4. 输出 `dist/store/Hindsight-<版本>-<架构>.fpk`

任何一项不过就退出，不会产出可提交的包。

## 四、提交商店

1. 打开 https://developer.fnnas.com/ （开发者中心）
2. 首次：创建应用，填写名称/分类/介绍
3. 上传 `dist/store/Hindsight-<版本>-<架构>.fpk`
4. 等解析成功 → 传商店截图 → 填写审核说明 → 提交审核
5. 审核通过后**还要点「发布上线」**，否则不会上架

## 审核说明建议（可直接粘贴）

> 本应用是 Hindsight（Agent 长期记忆系统，上游 MIT 许可）的飞牛原生封装。
>
> **架构**：本次仅提交 x86_64。ARM64 包已能构建但未在真实 ARM 设备验证，
> 故不提交审核，避免占用审核资源。
>
> **运行方式**：不依赖 Docker，以内置 Python + 嵌入式 PostgreSQL 原生运行。
> 安装包很小，运行时约 740MB 在安装时从本项目的 GitHub Release 下载（安装期需要联网）。
>
> **依赖**：管理界面（官方 Next.js 控制台）需要系统已安装 Node.js 20+。
> 未安装时记忆服务与 REST/MCP 接口照常工作，控制台显示提示页，不属于安装失败。
>
> **网络暴露**：API(8888) 与控制台(9999) 默认只监听 127.0.0.1，
> 仅通过统一网关 `/app/Hindsight/` 访问（网关已校验 NAS 登录状态）。
>
> **数据**：全部保存在本机 `@appdata/Hindsight`，无遥测、无回传。
> 仅当用户自行配置大模型接口时，待抽取文本会发送到该接口。

## 常见失败

| 现象 | 原因 | 处理 |
|---|---|---|
| `META-INF/signature.json` 缺失 | 用了 `--nosign` 或证书没传进去 | 确认 `SIGN_KEY`/`SIGN_CERT` 路径有效 |
| 上传后提示签名证书不一致 | 证书不属于当前登录的开发者账号 | 确认登录账号与申请证书时一致 |
| 解析失败 | manifest 字段或包结构异常 | 不要手改包内文件，改源后重新打包 |
| 图标被判不合规 | ICON.PNG 不是 64×64 | 本套装已处理，勿替换 |
