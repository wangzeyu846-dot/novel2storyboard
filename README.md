# 镜书 · 小说分镜工作台

JingShu is a local desktop app for turning Chinese novels into structured storyboards.<br>
A multi-stage pipeline keeps generated scenes and shots traceable to the source text.<br>
Two author reviews let you approve the adaptation plan and each episode's storyboard.<br>
Browse the bundled fictional example for free, without a model API key.<br>
Run generation with your own provider key after reviewing a cost estimate.<br>
The first release targets Apple silicon Macs and includes an unsigned DMG.

镜书把中文小说改编成**可检查、可修改、可追溯的结构化分镜**，供作者和小型创作团队在出图、出视频之前定稿。

## 先看示例

书架提供原创小说示例，打开后可浏览设定库、分集方案、剧本和分镜。示例只读，可免费查看。本页前四张为浅色，评测报告为深色。

![书架与免费示例入口](docs/assets/screenshots/library-light.png)

| 审核点 1 · 设定与分集 | 分镜工作台 · 镜头与时间线 |
|---|---|
| ![原创示例的角色与场景](docs/assets/screenshots/review-light.png) | ![原创示例的分镜工作台](docs/assets/screenshots/storyboard-light.png) |

| 数据看板 · 虚构运行记录 | 评测报告 · 随附的历史报告 |
|---|---|
| ![隔离夹具的数据看板](docs/assets/screenshots/dashboard-light.png) | ![深色历史评测报告](docs/assets/screenshots/report-dark.png) |

截图拍自实际 Electron 窗口。书架、审核和工作台使用内置示例，看板使用隔离的虚构运行记录。图中估算金额为夹具数据。

## 功能

- 导入 UTF-8 小说，预览章节与分段，核对报价后按节点生成。
- 在审核点 1 编辑角色与场景、检查剧情取舍和分集。分镜工作台支持逐镜编辑、原文追溯、保底标记、删除与逐集确认。
- 将分镜导出为 Excel、PDF 或 JSON 原样 ZIP。数据看板只读展示本地保存的响应、估算费用、修复、保底和作者操作，未记录指标明确标示。
- 独立查看带评测集、评分卡与样本说明的评测摘要，以及随附的历史评测报告。

## 架构与节点

数据从 **Python 流水线 → FastAPI 本地服务 → Electron 主进程和预加载 → React 界面**。页面通过共享合同展示后端状态与统计。节点中间产物落盘，人工修改后按需重跑下游。

| 节点 | 产物 |
|---|---|
| N0 切章切段 | 按章节拆分、按段落编号 |
| N1 章节理解 | 情节点、人物与场景线索 |
| N2 设定库 | 角色卡和场景卡，标注原文依据或推断 |
| N3 剧情压缩与分集 | 剧情取舍、分集大纲。进入**审核点 1**，作者确认改编方案 |
| N4 剧本化 | 逐集生成场次、对白、动作与旁白 |
| N5 分镜拆解 | 为剧本行生成结构化镜头草稿 |
| N6 组装与校验 | 还原台词与出处、校验正式分镜。进入**审核点 2**，作者逐集确认 |

设计理由可查 [ADR-002 第一版范围](docs/decisions.md#adr-002-第一版范围只做小说--结构化分镜)、[ADR-010 节点方案](docs/decisions.md#adr-010-节点方案先做作品级规划再逐集生产方案乙)、[ADR-019 按节点评测](docs/decisions.md#adr-019-评测体系按节点评测--小型对照服务于面试)、[ADR-022 修复与重试](docs/decisions.md#adr-022-重试机制小问题由程序修最后一次重试从头生成)和[节点设计](docs/specs/2026-11-16-pipeline-nodes-design.md)。

## 评测结果

历史报告使用《阿Q正传》和项目原创网文。在分集计划提示词的小实验中，「钩子具体性」的评委均分从 2.0 到 4.0，每版运行 3 次。对照组的拆节点实验只运行了 1 次。历史报告记录 30 条校准样本，标注由 AI 代为完成，历史的完全一致率由 53% 到 67%，改版和验证用了同一批样本。

当前独立评测快照包含 66 组，48 组有满足展示条件的组内评委均分。人工完全一致率和相差不超过一分的一致率在快照中均为未知。部分历史实验缺模型或评测指纹，组内分数仅用来阅读该组。实验结果也不对应当前作品的质量。[历史评测报告](docs/eval/report.md) · [原始汇总表](docs/eval/report-data.md) · [只读快照](docs/eval/dashboard-summary.json) · [素材来源与限制](docs/open-source-materials.md)

## 从源码运行

环境为 Apple 芯片 Mac、Python 3.12、uv 以及 Node.js 24（至少 24.22.0，低于 25）。从项目根目录执行：

```sh
uv sync --locked
cd desktop
npm ci --cache .npm-cache
npm run dev
```

启动后在书架点击「进入示例作品」。源码构建、测试和文件位置详见[桌面开发说明](desktop/README.md)。

## 自己打包

完成源码依赖安装后，在 `desktop/` 运行 `npm run package:mac`。构建使用 PyInstaller 和 electron-builder，生成 `desktop/release/novel2storyboard-0.1.0-arm64.dmg`，包内含后端。可在本机用 `npm run test:e2e` 校验产生的 DMG。

## 从 GitHub Release 安装

正式 Release 发布后，打开仓库的 **Releases**，下载 `novel2storyboard-0.1.0-arm64.dmg`，将 `shasum -a 256 novel2storyboard-0.1.0-arm64.dmg` 的结果与 Release 的 SHA256 比对。

同一 Release 同时附有 FFmpeg 对应源码 `ffmpeg-source-9db86ce5.tar.xz`，内含构建和替换动态库的方法。 [第三方许可告知](THIRD_PARTY_NOTICES.md)

1. 打开 DMG，把「镜书」拖到「应用程序」，再从「应用程序」尝试打开。
2. 应用使用临时签名，没有 Developer ID 签名或公证。首次打开若显示「未打开“镜书”」，并提示 Apple 无法验证应用是否包含恶意软件，点「完成」。确认来源和指纹后，打开「系统设置 → 隐私与安全性」，在「安全性」中点「仍要打开」。
3. 按系统提示进行身份验证并确认打开。放行仅针对这一应用。[Apple 安装与放行说明](https://support.apple.com/en-us/102445)

## 费用与局限

浏览示例、评测报告和已有记录免费。生成使用你自己的模型服务密钥。应用先显示预计费用，由你确认后才发起模型调用。实际费用以供应商账单为准。

桌面版本当前只面向 Apple 芯片 Mac。作品需要作者审核。N5 在部分旧试跑里镜头数量偏少，分集和分镜时长也可能偏离目标。评测样本量小，历史记录有证据缺口。产品交付范围到结构化分镜。

## 许可证

项目软件使用 [MIT](LICENSE)。小说、示例和评测素材按[素材说明](docs/open-source-materials.md)标注出处与再分发边界。第三方组件适用各自的许可证。
