# 镜书桌面开发

开发版从 Electron 书架进入作品。无需密钥即可浏览原创示例的审核点 1、剧本和分镜，也可以导入小说、预览切章、创建作品并查看报价。使用自己的密钥并确认运行后，才会产生模型费用。审核点 1 与分镜工作台已支持编辑和免费确认；内置示例保持只读。M4 安装包增加 Excel、PDF、JSON 导出及离线历史评测报告，已于 2026-11-28 验收通过。

命令行作品沿用 `n2s approve review1` 和 `n2s approve E01` 确认审核，均通过 `--run` 指定作品目录。M1 安装包已包含流水线。免费浏览示例、导入三章以及首次生成的费用明细见[桌面验收说明](ACCEPTANCE.md)。完整开发日志未公开。

## 环境

- 仅 macOS 苹果芯片，Node 24（本机验证版本 24.22.0）。
- 在本目录执行 `npm ci --cache .npm-cache`，按 `package-lock.json` 安装固定版本。
- Python 在仓库根目录执行 `uv sync --frozen`；Mac 使用 `.venv`。
- Linux 协作者使用 `UV_PROJECT_ENVIRONMENT=.venv-linux uv run ...`，两侧不得共用虚拟环境。
- `node_modules` 仅在 Mac 使用，不在 Linux 中安装或执行。

## 启动与验证

从源码检出运行 pytest 时，`test_cost` 的成本回归组会因缺少本地素材 `runs/aq_source/aq.txt` 而跳过，属于正常现象。

```sh
cd desktop
npm run dev
```

脚本先编译桌面主进程，再启动仅监听本机随机端口的 Vite 服务，确认监听成功后打开窗口。Electron 直接运行仓库 `.venv/bin/python` 启动后端，不自动同步依赖；首次使用需先在仓库根目录完成 `uv sync --frozen`。React 页面修改后自动更新；修改 `electron/` 主进程代码需退出并重新运行。

空闲时，红色关闭按钮、Cmd+W 或 Cmd+Q 会退出应用并清理后端。任务启动中或运行中，窗口会询问是否继续运行、停止后退出或强制退出。选择停止后退出会等待当前产物落盘；强制退出时当前请求可能已经收费。终端 Ctrl+C 也会清理本次启动的进程。

| 命令 | 用途 |
|---|---|
| `npm run typecheck` | 检查界面和主进程的 TypeScript 严格类型 |
| `npm run build` | 构建界面与 Electron 主进程，包含类型检查 |
| `npm start` | 打开最近一次构建的本地页面，无需 Vite |
| `npm test` | 先编译主进程，再运行存储、IPC、后端与开发进程测试；最新通过数见 devlog |
| `npm run test:smoke` | 在隔离目录运行真实 Electron 冒烟，覆盖设置、导航、示例审核与分镜浏览、新建报价、窗口菜单及退出清理，需要 Mac 图形会话 |
| `npm run build:backend` | 使用仓库 Mac `.venv` 中的 PyInstaller 构建 arm64 后端，不同步或重装依赖 |
| `npm run package:mac` | 依次构建界面、主进程和后端，再用 electron-builder 生成未签名、未公证的 arm64 `.app` 与 `.dmg` |
| `npm run test:e2e` | 只读挂载 DMG，在临时目录中的原样副本验证内嵌模块、提示词、示例、三章流水线、窗口与退出。模拟供应商只监听本机，系统键盘测试需要 Mac 图形会话和辅助功能授权 |

`npm run build` 只构建页面和主进程；需要交付安装包时使用 `npm run package:mac`。开发时 Dock 和系统菜单可能仍显示 Electron，打包版名称为“镜书”。

## 数据看板的安装包资源与复验

开发版由启动脚本显式传入仓库的 `docs/eval`。打包版按应用的 `Contents/Resources/reports` 定位评测资源，用 `--evaluation-resource-root` 传给随包后端。该目录只分发独立评测快照 `dashboard-summary.json` 与既有历史报告 `report.md`。作品看板读取本机作品与观察记录；评测快照缺失或损坏时，评测区显示不可用，作品区与历史报告仍可浏览。

书架中的只读示例来自项目原创的 `packaging/examples/webnovel/`。安装包沿用 M1 起的示例清单，保留原文追溯所需的小说文本。用户作品、评测集小说和校准材料均排除在分发范围外。

在 Mac 图形会话内，先运行 `npm test`、`npm run build` 和 `npm run test:smoke`。源码通过后，运行 `npm run package:mac` 和 `npm run test:e2e` 检查只读挂载的 DMG、固定资源及故障场景。若需复验八步页面操作，可从只读挂载的 DMG 复制出“镜书.app”，在 `desktop/` 下运行以下命令，两个参数分别填入原样应用路径和新的空证据目录。

```sh
node tests/packaging/dashboard-acceptance.mjs "原样副本/镜书.app" "test-results/本次看板代验"
```

脚本使用临时书架。第八步模拟渲染器断网，打开 macOS 存储面板后，选择终端打印的“导出文件”目录并保存 ZIP，脚本会核对集数、镜头数及原件字节。结果表、截图和导出实物写入本次证据目录。验收步骤与证据索引见[桌面验收说明](ACCEPTANCE.md)。

2026-11-28 的首轮安装包已通过最终 23 项打包回归与八步原样包代验。实际导出的 E01 共 9 镜，代验期间模型请求 0 次、费用 0 元。八步结果表和 34 张截图位于 `test-results/dashboard-package-acceptance/task10-8mzjq8bo/walk-01/`。用户验收待 Claude 审查后决定。

## M4 导出与报告交付（已验收，2026-11-28）

用户授权 Codex 代验，依据原样包无密钥代跑的 8 步结果和 Claude 对证据的核对判定 M4 通过；用户本人未查看截图或结果表。短暂等待态未截图、渲染器模拟断网、未在另一台未装 Python 的 Mac 实测三项例外保留。本次只更新文档，未重跑测试或打包。

M4 不需要模型密钥即可导出已存分镜或阅读历史评测报告。默认仅导出有效确认的集；开启“包含未确认”后可选择未确认内容，文件保留审核状态、保底和待补全标记。JSON 以 ZIP 交付原始字节，PDF 使用系统苹方纯文字排版，Excel 为固定 15 列。

打包资源新增且仅新增固定报告 `Contents/Resources/reports/report.md`，及 `Contents/Resources/licenses/` 中 XlsxWriter、markdown-it-py、mdurl 三份许可证。报告与许可证按源文件原字节收录；不收录报告链接目标、校准材料或完整 docs。主进程给随包后端显式传入固定报告路径，不从当前目录或外部环境猜路径。

`npm run test:e2e` 从只读 DMG 复制原样应用，检查资源/许可证白名单、报告原字节、缺资源降级、三格式实际文件和离线无密钥桥接。系统对话框与外部 Excel/Numbers、“预览”、访达的实际操作另行留图，详见 [M4 已验收记录](ACCEPTANCE.md)。证据位于忽略目录 `desktop/test-results/m4-acceptance/`，不提交。

本机包含 Python；随包后端与限制 PATH 的测试证明没有开发环境运行依赖，不代表另一台未装 Python 的 Mac 已验收，该机最终安装与离线阅读检查移到 M5 打包发布。首次安装、真实钥匙串和发行签名的既有边界保持不变。

## M1 打包与交付（历史记录）

在 `desktop/` 执行 `npm run package:mac`。首次构建前需已安装锁文件中的 PyInstaller 与 electron-builder 开发依赖；构建脚本复用现有 Mac `.venv` 和 `node_modules/electron/dist`，不会重新安装依赖。只支持在 macOS 苹果芯片上构建 arm64 产物。

- 安装包：`desktop/release/novel2storyboard-0.1.0-arm64.dmg`。
- 应用：`desktop/release/mac-arm64/镜书.app`。
- 随包后端：`.app/Contents/Resources/backend/jingshu-server`，包含 Python 运行时，不调用仓库 `.venv/bin/python`。
- 后端单文件内含 `pipeline`、`schema`、`server`、模型客户端和 `novel2storyboard/prompts/n1.md` 至 `n5.md`。提示词按原始字节收录，位置与流水线读取方式一致。
- `.app/Contents/Resources/n2s.example.toml` 提供新作品默认配置，`examples/webnovel/` 是按清单收录的 25 个示例文件。可写作品保存在应用数据目录。
- 应用界面与主进程：`.app/Contents/Resources/app.asar`，只收录 `dist/`、`dist-electron/` 和 `package.json`。

PyInstaller 从服务入口分析必要依赖，显式带上 `opentelemetry-api` 包元数据及其上下文入口。electron-builder 仅复制上述构建资源，不复制 `.env`、`n2s.toml`、`runs/`、`evalruns/`、测试目录、`.venv-linux` 或用户应用数据。构建中间文件在 `desktop/build/`，electron-builder 缓存在 `desktop/.builder-cache/`，产物在 `desktop/release/`；这些目录均不提交。

外观偏好与加密后的密钥在 `~/Library/Application Support/镜书/`，不写入 `.app`。打包版退出也会关闭随包后端；无需从终端启动。当前仅提前验证本机打包，不等同于 M5 的“在另一台未安装 Python 的 Mac 上验收”。产物内容、体积及真实测试结果见本次 devlog。

本版 DMG 为 134.07 MiB，应用文件合计 272.42 MiB，单文件后端 19.50 MiB。最终指纹、与 M0 的体积对照及审查事项见开发日志（完整记录未公开）。正式图标与发行完善留到 M5。

任务 6 新增直接开发依赖为 PyInstaller 6.22.3、electron-builder 26.18.0。Python 新增 6 个间接锁定包（Mac 实装 4 个、Windows 条件 2 个），npm 新增 264 个间接锁定条目；原有依赖均未升级或删除，统计明细在 devlog #80。任务 7 不新增依赖、不打包字体。

应用使用完整的临时签名，没有 Apple 开发者签名或公证。首次打开若显示「未打开“镜书”」，并提示 Apple 无法验证应用是否包含恶意软件，点「完成」。确认来源与指纹后，到「系统设置 → 隐私与安全性」的「安全性」区域点「仍要打开」，再按系统提示进行身份验证并确认打开。放行仅针对这一应用。 [Apple 官方打开说明](https://support.apple.com/zh-cn/102445) · [用户验收说明](ACCEPTANCE.md)

用自己的 `libffmpeg.dylib` 替换应用副本中的动态库后，须在打开前运行 `codesign --force --deep --sign - "镜书.app"`，重新封印资源。构建和替换步骤随 FFmpeg 对应源码包提供。

## M0 验收时的外观与窗口

窗口使用 `titleBarStyle: "hiddenInset"`，原生红绿灯位于侧栏上方；52px 工具栏可拖动，按钮不可拖动。侧栏宽 220px，最小窗口 1280×800，书架与设置均不使用固定右栏。视觉以 [Claude 设计规范](../docs/specs/2026-11-22-jingshu-visual-design.md) 为准，故事文字使用系统宋体，界面使用苹方。

设置中的“主题”提供“跟随系统 / 浅色 / 深色”，没有已存偏好时默认 `system`；已有浅/深偏好继续有效。选择跟随系统时，页面实时响应 Mac 外观变化；显式选择浅色或深色时保持该选择。偏好由主进程保存在 `app.getPath("userData")/appearance.json`，只存外观枚举、不存密钥，开发模式更换端口后仍保留。偏好读写沿用主框架 IPC 校验，失败在设置行附近显示中文提示。

“窗口”菜单提供 Cmd+M 最小化与 Cmd+W 关闭并退出。按 macOS 原生菜单角色实现，自动冒烟核对菜单注册；真实系统按键已核对最小化及退出后端清理。

在本目录用 `tests/smoke/capture-shell.mjs` 生成五张设计审查截图：`书架-浅色.png`、`书架-深色.png`、`设置-浅色.png`、`设置-深色.png`、`设置-浅色-输入框聚焦.png`，输出目录为 `desktop/test-results/design-review/`。设置截图包含已保存的“尾号 7391”和另一家服务商展开编辑的状态；另写 `截图检查.json` 记录窗口尺寸、横纵向溢出、输入框焦点及尾号布局。

脚本默认启动隔离开发应用；`JINGSHU_PACKAGED_APP` 指定已构建的 `.app`，`JINGSHU_CAPTURE_NATIVE=1` 改为截取该隔离进程的原生窗口，包含红绿灯。任务 7 的打包版截图命令为：

```sh
JINGSHU_PACKAGED_APP="$PWD/release/mac-arm64/镜书.app" JINGSHU_CAPTURE_NATIVE=1 node tests/smoke/capture-shell.mjs "$PWD/test-results/design-review"
```

脚本使用隔离临时目录、模拟加密与虚构值，不加载已有密钥。窗口与内容区均为 1280×800；Retina 截图可能为两倍像素。原生截图需要系统屏幕录制权限，只定位本次隔离应用窗口。截图目录已忽略，不纳入 Git，Claude 可从共享目录直接查看。

## 密钥设置

无需密钥也能打开书架和设置。设置支持 DeepSeek、通义千问。保存后仅显示尾号，并可更换或移除。开发版使用最新密钥为后续任务报价和运行，更换密钥后需要重新报价，已启动的任务继续使用原密钥。

保存时由主进程去掉密钥首尾空白（含粘贴带入的换行），保留中间空白，尾号按处理后的最后四个字符显示。启动读取密钥时，约 1 秒后仍未完成会显示“正在等待系统钥匙串授权…”，授权最多等待 2 分钟；解密完成后才开始后端的 10 秒启动计时。拒绝授权会提示在设置中重新设置，关闭应用仍可取消等待。

打开打包版或保存设置时可能弹出系统钥匙串授权框，尤其在开发版与打包版切换、重新打包之后；**选“允许”即可**。若系统要求解锁，请只在 macOS 系统弹窗中完成；无需将系统密码或真实模型密钥提供给协作者。真实钥匙串交互由用户亲手验收，自动化模拟加密结果不能替代这一步。

主进程使用 Electron 异步 `safeStorage` 加密，密文与尾号保存在 `app.getPath("userData")/secrets/`（当前 Mac 默认是 `~/Library/Application Support/镜书/secrets/`），不写项目目录。目录权限为 `0700`、文件为 `0600`；同目录临时文件写完整后原子替换，失败不破坏旧值。系统加密不可用时拒绝保存，不回退明文；密文读取失败会提示重新设置。

桌面主进程从系统保护的存储读取密钥，在创建后端时注入 `DEEPSEEK_API_KEY`、`DASHSCOPE_API_KEY`。页面只能读取配置状态和尾号。终端环境和仓库中的 `.env` 不作为桌面密钥来源。

全部自动化测试使用虚构值与临时目录。Electron 冒烟在主入口加载前设置隔离应用目录，并替换 `safeStorage` 为测试加密实现；生产入口不导入模拟实现。测试不访问用户真实钥匙串或已有密钥，因此通过结果不代表已验证真实钥匙串交互。

打包测试通过外部 inspector 在应用模块执行前暂停，校验暂停位置后设置临时 userData/sessionData 与模拟加密；隔离断言成功才恢复执行。它使用 DMG 中未经修改的应用，不给生产入口加入测试开关。测试失败时有等待期限及进程清理，结束后卸载映像并删除临时副本。

任务 7 的尾号取证尚未复现用户看到三位的现象：两家服务商在隔离打包版使用 Mac 系统按键输入虚构值后，保存参数、测试文件和界面均完整显示 `7391`。新增真实键盘回归检查在旧包上已经通过，属于补齐输入路径覆盖，不能称为已定位或修复根因。新版尾号块保持四位不换行，用户复验时再核对；若仍出现三位，继续按截图排查。

## 已核对的官方依据

- [Vite 入门及 Node 要求](https://vite.dev/guide/)：当前 Node 满足构建要求。
- [Electron 窗口安全](https://www.electronjs.org/docs/latest/tutorial/security)：隔离、沙箱、禁用 Node 集成、限制导航与新窗口。
- [Electron 沙箱 preload](https://www.electronjs.org/docs/latest/tutorial/esm)：preload 使用 `.cts` 编译为 CommonJS，保留沙箱与上下文隔离。
- [Electron 的 ESM 加载时序](https://www.electronjs.org/docs/latest/tutorial/esm)：主入口先完成模块加载，再在就绪回调中创建窗口。
- [Electron safeStorage](https://www.electronjs.org/docs/latest/api/safe-storage)：使用当前 Electron 45 支持的异步可用性检查、加密与解密接口，不使用已弃用的同步接口。

后端环境仅保留必要系统变量、本次随机令牌与从安全存储读取的两项密钥。页面只获得连接状态和密钥配置状态；设置功能沿用主框架 IPC 来源校验、隔离与沙箱。

- [Electron 原生菜单角色](https://www.electronjs.org/docs/latest/tutorial/menus)：窗口菜单沿用系统 close/minimize 角色；macOS 原生动作单独用系统按键核对。
