# 镜书 M3 非界面实现计划

> 文中提交号指开发仓库，公开仓库不含这段历史。

> **状态**：**M3 ✅ 已验收（2026-11-26）**。用户查看 Codex 正式代验的 27 张截图和中文结果表后判定通过，Claude 已核对证据并将 `45abb18` 合入 main。本轮 `codex/m3` 先快进到 `main ece912d`，只做三文档验收收尾，正式代验与“用户验收”均已勾。代验结果保持 8 步通过、0 步失败；第 6 步无保底素材未执行，第 8 步为用户批准的虚构密钥加本机地址例外，不改写成全部通过。原作保护、费用和新包基线仍见既有记录。未改代码、未重包、未重复测试或调用模型；提交后停等 Claude 审查，不推送。M4「导出与评测页」未开始，“数据记录”（作者修改次数、网络重试）按用户决定排在数据看板之前。
> **执行者说明**：后续各项获同意后使用 `superpowers:executing-plans` 逐项推进，可委派独立只读核对。每项先写失败测试，再实现、验证、记录和提交，随后停等 Claude 审查与用户确认，不连续实施下一项。第八节已拍板的内容已落实到任务；验收素材已由用户自行生成，代验结果见第七节，不包含任何新的付费授权。
> **分工**：Codex 负责 Python、Electron 桥接、共享合同及打包验证；Kimi 负责分镜工作台界面与界面测试；Claude 审查和交接。任务 1 合同先行，审查合入后供 Kimi 开始界面。本计划里的方法不代表运行时已经可用。

**目标**：通过四个固定桌面入口修改单镜头、处理保底镜头、删除镜头和确认本集；重新生成继续使用现有报价与任务接口，明确提示人工修改覆盖，并让快照、总览和后续报价反映最新状态。

**架构**：Python 仍是保存、业务校验、确认和费用的唯一来源。新增服务适配层把单镜头请求应用到占用内读取的最新分镜，复用 M2 的内存暂存、整组发布及恢复机制；Electron 只代理固定路由并校验传输形状。页面仅调用 `window.jingshu`。

**技术栈**：沿用 Python 3.12、Pydantic、FastAPI、Electron、TypeScript、pytest、Node 内置测试与 Playwright；不新增依赖，不改变正式分镜 Schema、Prompt 或费用算法。

**设计依据**：`AGENTS.md`；`docs/decisions.md` 中已确认的分镜保存、审核、过期及协作决策；桌面规格 `docs/specs/2026-11-21-desktop-app-design.md` 第 10 节 M3 行；`docs/collab/前端接口需求.md` 需求 3（Claude 于 2026-11-23 审查同意）；M2 实现计划的任务划分与合同/桥接做法。规格原表的“用户亲手点”按用户本轮决定改为 Codex 隔离代跑、用户看证据拍板，本轮不改规格。

## 一、基线、范围与全局约束

- 计划起点为 `main 72920b6`，分支为 `codex/m3`；任务 1 基线为 `8f5c47d`，任务 2 实施前快进同步 `main 24e0026`，任务 3 实施前快进同步 `main 3cbca30`，任务 4 为 `4b4e137`，任务 5 为 `6184164`；任务 6 免费部分基线为 `d75eaf9`，新包构建基线为 `859e4f3`，正式代验前同步 `main 5ae9b90`。本轮验收收尾前快进 `main ece912d`，只更新验收、devlog 和本计划；M2 结论不变，M3 已通过用户验收，不重包、不重复测试、不调用真实模型。
- M3 非界面范围是 `editEpisodeShot`、`markShotHandled`、`deleteEpisodeShot`、`approveEpisode`，以及既有重新生成、过期与 `keepArtifact` 的桌面接入验证。剧集列表、卡片/胶片带、时间线、属性面板、追溯高亮与交互均归 Kimi。
- 每次写入都在作品占用内重新读盘，只以目标 ID 修改目标镜头。其他镜头的最新修改保留；删除时原核心允许重排同场镜头 `order`、移除空场。不能把页面缓存的整集覆盖回去。
- 写操作与运行任务、参数修改及其他审核写入共用 `ProjectAccess`；同作品忙立即返回，不排队。内置示例所有写入、确认、重新生成与保留操作均拒绝，不能只靠界面隐藏按钮。
- 四个新写入口失败时不改变任何作品产物、状态、调用记录或书架索引。核心函数可能先改状态，因此必须在暂存对象上执行；成功只发布本次允许的文件组。
- 只复用现有 `save_board`、`mark_handled`、`delete_shot`、`save_episode`、`confirm_review2`、`mark_human_edits`、`deleted_shots` 及重跑/过期/保留逻辑。不复制一套业务校验；用户已同意从保存逻辑抽出共用行引用检查，供保存、确认及保留复用，放入任务 2。除此之外不增加业务规则，尤其不增加“禁止基于过期 N4 重跑 N5”的关口。
- 不改 `desktop/src/**`、`docs/design/**`、`desktop/tests/smoke/shell.test.mjs`、`settings.test.mjs`、`capture-shell.mjs`。Kimi 提供界面选择器和走查结果，Codex 不因界面测试失败改其文件。
- 全程中文，新增文件按职责拆分、目标不超过 300 行；同一问题修 3 次不成就停交用户。保留未跟踪校准材料、历史交接、验收截图和本机台账。
- 自动化使用临时作品、假模型或本机假供应商及模拟密钥存储，不读取真实密钥或钥匙串。真实作品只在任务 6 确定素材后只读复制，不改原作品和设置。倾向由用户在自己的镜书里按当时报价生成全部 3 集，再由 Codex 无密钥代验；Codex 不接触用户密钥，不在隔离副本里配置真实密钥或代为付费生成。

## 二、源码核对结论与复用边界

| 当前实现 | M3 处理与限制 |
|---|---|
| `pipeline/edits.py::save_board` 检查分镜 `line_ids` 是否存在于当前剧本，重算提示，调用唯一 `save_episode`，本集状态变为 `awaiting_review` | 作为编辑、处理、删除的共同保存入口；保留原输入指纹。保存后重新计算过期，不能把保存当成 `keep` |
| `episode_io.save_episode` 先重新验证 Schema，再做跨对象校验；普通镜头或集/场问题拒存，保底镜头部分跨对象问题可记入镜头后保存 | 不改成“任何提示均禁止保存”，也不放过格式错误。占位可保存不代表可确认；是否通过交原核心 |
| `mark_handled` 只把 `needs_human` 改为 `draft` 并清该镜头 `issues`；仍有占位抛 `ShotNotReady` | 只有作者明确操作才调用，保存有效内容不会自动标记已处理。定位复用 `shot_placeholders` 的路径，不解析中文异常 |
| `delete_shot` 保留剩余镜头 ID，重排每场的 `order`，删空场，不重排场 ID/场顺序 | 不新增历史编号表。删除最后一镜会因现有 Schema 不允许空剧集而拒绝，整组不写；不自创“至少几个镜头”规则 |
| 上述两函数对缺失 ID 可无动作，对重复 ID 不保证唯一操作 | 服务以锁内最新对象做唯一目标定位；缺失/歧义返回刷新问题，不按旧数组位置或第一个匹配项修改 |
| 旧界面只改既有台词文字；保留说话人、类型、情绪及 `line_ids`；角色保留原 `outfit_id`，新角色默认“自然”“画面内” | 适配器照旧行为映射白名单字段；用户决定维持旧台词按顺序 `zip(..., strict=False)` 更新，不加条数相等或版本校验；重新生成后由 Kimi 刷新表单 |
| `confirm_review2` 检查审核 1 有效、N4/N5 过期、必需产物、保底/占位及跨对象问题；成功把本集和各镜头设为 `approved` | 在暂存内调用，失败丢弃所有状态变化；成功不确认其他集，不发起模型调用。台词与剧本不同是成功后的提示，不是拒绝条件 |
| 确认返回的 `ReviewResult.warnings` 含台词对比，但现有分镜视图不包含该提示 | 用户已同意在读取快照时复用 `dialogue_warnings` 重算并合入 `EpisodeSnapshot.warnings`；确认响应与随后刷新一致，不落盘，不作为拒绝条件，任务 4 实现 |
| `mark_human_edits`、`deleted_shots` 比较当前分镜与最近生成的 `.pristine` | 复用当前“已改”和删除列表；只处理状态不等于内容修改，删除后 `order` 改变也可能被算作已改；不能据此推导累计编辑次数 |
| 读取页可在缺 `.pristine` 时展示，确认却要求它存在；覆盖检查在缺失/损坏时保守提示 | 不用当前分镜补造 `.pristine`，不伪造“未修改”。如实报告缺失或损坏；重建仍须经报价和覆盖确认 |
| 保存会拒绝失效剧本行；`keep_as_valid` 与 `confirm_review2` 的跨对象校验不检查剧本行 ID | 用户已同意任务 2 抽取保存中的行引用检查，给 `confirm_review2` 与 N5 的 `keep_as_valid` 复用，并补核心回归；不改旧作品 `line_ids=None` 的兼容行为，不增加过期 N4 的重跑禁令 |
| 已有 `CostQuote.humanChanges`、`StartJobInput.force` 与内容指纹复核 | 不新增绕过报价的重生成接口，不新增客户端价格或“已授权”标志。覆盖清单继续以核心当前/原始对比为准 |

旧界面映射的核对来源为删除 Streamlit 前的 `7eab1f3^:src/novel2storyboard/ui/shot_card.py`，只用于确认历史行为，不恢复 Streamlit 依赖。

## 三、给 Kimi 的合同草案

### 3.1 四个方法与字段

任务 1 在 `desktop/shared/contracts.d.ts` 增加 `M3API`，由 `JingshuAPI` 继承；详细类型放 `desktop/shared/review2-models.d.ts` 并具名导出。全部 M0～M2 方法保留。对外 camelCase，Python 内部与落盘继续 snake_case。

```ts
interface M3API {
  editEpisodeShot(projectId: string, episodeId: string, shotId: string,
    values: ShotEditValues): Promise<ApiResult<EpisodeSnapshot>>;
  markShotHandled(projectId: string, episodeId: string,
    shotId: string): Promise<ApiResult<EpisodeSnapshot>>;
  deleteEpisodeShot(projectId: string, episodeId: string,
    shotId: string): Promise<ApiResult<EpisodeSnapshot>>;
  approveEpisode(projectId: string, episodeId: string): Promise<ApiResult<EpisodeSnapshot>>;
}
interface ShotEditValues {
  summary: string;
  shotSize: ShotSize;
  cameraAngle: CameraAngle;
  cameraMovement: CameraMovement;
  beat: Beat;
  keyframe: string;
  action: string;
  durationSec: number;
  characters: { characterId: string; expression: string; posePosition: string }[];
  dialogues: string[];
}
```

枚举均引用 `read-models.d.ts` 的现有类型，不另造选项。`values` 是目标镜头的一组完整可编辑值，不是整集或任意 JSON 补丁；ID、`order`、`sourceRef`、`lineIds`、`status`、`issues`、人工修改标记、服饰、台词说话人/类型/情绪都不能由该请求覆盖。

- 同 ID 的既有出镜角色只更新表情和站位，保留服饰；移除角色只改该镜头。新增角色第一次保存沿旧界面使用“自然”“画面内”，随后可编辑；请求不得借此新增设定库角色，角色合法性由核心检查。Kimi 的新增角色初始值与该行为一致。
- `dialogues` 是与当前台词顺序对应的文字数组；只更新原有条目的 `text`，不增删台词。按用户决定严格沿旧实现：少传保留其余文字、多传不新增条目，不加陈旧表单冲突或版本校验。重新生成后由 Kimi 刷新表单。
- 成功返回与 `getEpisodeSnapshot` 同形的完整最新快照，含现算提示、追溯、人工修改/删除结果及旧作品警告；普通作品 `readOnly=false`，示例仍为 true。读取未生成集仍是既有 `available:false`，对该集写入则返回缺少产物，不虚构空集供保存。
- 本集审核状态继续从 `getProjectOverview` 读取；现有 `EpisodeSnapshot` 没有集级审核状态字段。四个操作成功后，Kimi 刷新总览；要继续运行时另取新报价，不从快照自行推断费用或关口。
- **任务 1 冻结显示语义，任务 4 实现**：`EpisodeSnapshot.warnings` 包含读取时用 `dialogue_warnings` 重算的台词提示，保存、确认后及刷新均保持一致；不落盘、不变成硬拒绝。`CostQuote.humanChanges` 继续为 `string[]`，镜头项由服务端转换为“第 N 场 · 镜 NN”（如“第 1 场 · 镜 02”），删除项保留“（已删除）”。仍在当前分镜的镜头使用当前场数组从 1 枚举的 `sceneNo` 与镜头 `order`，与 Kimi 现有镜号一致；删除项使用 `.pristine` 的原场数组序号及原镜头 `order`，不从内部 ID 后缀或 `scene.order` 猜显示号。镜号至少两位，不截断更长编号；一份报价涉及多集时，服务端给镜头标签加所属集的中文前缀以免混淆。无法可靠定位时用中文整集提示，不猜镜号。内部 ID 仅作请求/定位/核心比较键，Kimi 直接展示服务端标签，不解析中文警告来猜对象。
- 同一镜头两次完整保存是后一次覆盖其可编辑字段，不提供字段合并；只保护其他镜头不被旧快照覆盖。应用作品占用不协调外部编辑器同时写盘。用户已决定不加版本参数，不能声称识别重生成后复用 ID 的旧表单。重复 `mark_handled` 维持现状：普通镜头处理函数不改内容，但随后保存仍可能重开集审核，不新增幂等或拒绝规则。

### 3.2 问题定位与失败

`Issue.target` 扩为 `Review1Target | Review2Target | null`，继续允许旧问题省略。需求 3 的形状保持如下；M2 的 `section:"episodes"` 为复数，M3 的 `section:"episode"` 为单数，不能互相混用。

```ts
type Review2Target = {
  section: "shot" | "episode";
  episodeId: string;
  shotId?: string;
  field?: string;
};
```

`field` 在 Python 和 Electron 使用同一白名单约束：`summary/shotSize/cameraAngle/cameraMovement/beat/keyframe/action/durationSec/characters/dialogues/lineIds/sourceRef`。嵌套路径仅允许 `characters[i].characterId/outfitId/expression/posePosition`、`dialogues[i].type/speakerId/text/emotion`、`lineIds[i]`、`sourceRef.chapter`、`sourceRef.paragraphs`，其中斜线表示可选字段名，实际值如 `characters[0].expression`，i 为非负安全整数。其他深层问题退回所属顶层字段或镜头，不接收任意点路径。只有确认当前镜头 ID 唯一时才带 `shotId`，有可靠字段来源才带 `field`；数组下标根据本次候选对象生成，不用浏览器旧数组。集/场/重复编号问题回退本集；只读字段可定位说明原因，不因此开放编辑。

| 情况 | 错误与定位 | 应用行为 |
|---|---|---|
| 镜头已被删除或不属于本集 | 新增 `episode_shot_missing`，`{section:"episode",episodeId}` | 中文说明目标已不存在、请刷新；不声称能跳到已删除卡片，不写 |
| 镜头 ID 重复，无法唯一选中 | 新增 `episode_shot_ambiguous`，定位本集 | 不取第一个，不写 |
| 当前剧本已没有分镜引用的行 | 保留核心 `unknown_line_id`，定位该镜头 `lineIds` | 说明需处理当前剧本/分镜关系；只读字段不能被页面改写。不能仅凭该错误断言一定发生过重跑，手改坏引用也可能触发 |
| 剧本或分镜过期、审核 1 已失效 | 保留 `stale`、`review1_not_current` 等核心 code，定位本集 | 说明过期原因，继续使用现有重跑/保留流程；不能自动 keep 或继续调用模型 |
| 必需文件未生成、文件读不出 | `missing_artifact`、`project_unreadable` 或既有安全格式问题，定位本集 | 区分缺失与损坏，提示刷新/查看问题，不覆盖坏文件，不泄露绝对路径或原始异常 |
| 具体字段格式或占位问题 | 复用 `invalid_value`、`invalid_choice`、`placeholder` 等，定位当前镜头及字段 | Pydantic 位置用 `validation_error_issues`；占位用 `shot_placeholders`，不解析中文 message |
| 跨对象校验只给镜头 ID | 保留原 code，按确定含义映射，如 `unknown_character→characters`、`unknown_speaker→dialogues`、`duration_exceeds_max→durationSec` | 涉及多个字段或位置不可靠时只到镜头，不编造更细位置 |
| 同作品忙 / 示例只读 | 409 `project_busy` / 403 `read_only_example`，target=null | 在暂存和事务前拒绝；别的作品可操作 |
| 参数形状/未知字段/非法路由 | 422 `invalid_parameter`，IPC `invalid_input` | 不发任意路径请求；可识别合法目标时定位，否则 null |
| 整组写入失败 | 500 `storage_error`，target=null | 恢复旧组；中断交既有恢复机制，不承诺物理介质损坏仍可恢复 |

确认拒绝保留逐条核心问题，不能全部替换成一个“确认失败”。诊断继续经既有净化流程；作者正文不当异常文字清洗。写请求超时不自动重发，先重读快照再决定下一步。

## 四、服务、状态与重新生成

### 4.1 文件职责与固定入口

下表 `server/` 均指 `src/novel2storyboard/server/`，`pipeline/` 指 `src/novel2storyboard/pipeline/`。

| 文件 | 计划职责 |
|---|---|
| 新增 `server/review2_models.py`、`review2_targets.py` | 请求 DTO、M3 target 和核心问题转换；复用现有字段类型与中文转换，不另写业务校验 |
| 新增 `server/review2_changes.py` | 最新对象中的唯一镜头定位、白名单值映射、调用 `mark_handled/delete_shot/save_board` |
| 新增 `pipeline/line_refs.py`；修改 `pipeline/edits.py`、`review.py`、`runner.py` | 从 `save_board` 原样抽取行引用检查，供保存、确认及 N5 保留复用，错误码与旧作品兼容保持不变 |
| 新增 `server/review2_store.py`；修改 `server/storage.py` | M3 内存暂存与整组写入白名单；复用 `SnapshotStore` 及 M2 恢复机制，不把 M2 暂存直接放宽为任意产物可写 |
| 新增 `server/review2_service.py`、`routes_review2.py`、`review2_errors.py` | 四个服务入口、占用、原确认函数、成功快照/索引与安全失败返回 |
| 修改 `server/dto.py`、`snapshots.py`、`views/episode.py`、`app.py`，按需修改既有路由装配文件 | target 联合、同份 `Captured` 剧集快照、读取时重算台词提示、普通作品权限及路由；共用已有净化与缓存发布 |
| 修改 `server/labels.py`、`quotes.py` | 把核心覆盖清单中的镜头项映射为中文场/镜标签；报价和启动复核使用同一映射，不改核心差异判断、金额或指纹 |
| 新增 `desktop/electron/review2-input.ts`、`review2-ipc.ts`；修改主进程、预加载、HTTP 白名单和 DTO 解码 | 四方法固定桥接；M3 target 在成功/失败响应中保留；报价、任务和 keep 继续原方法 |

固定 HTTP 入口拟为 `POST /projects/{project_id}/episodes/{episode_id}/shots/{shot_id}/edit`、同前缀的 `/handled`、`/delete`，以及 `POST /projects/{project_id}/episodes/{episode_id}/approve`。编辑体为 `ShotEditValues`，其余不接受业务体；只接受现有 ID 规则，不接受文件路径、URL、价格或客户端状态。全部沿用服务令牌及可信窗口主框架保护。

### 4.2 一次写入的顺序

1. 校验传输形状，取得同一 `ProjectAccess.write(project_id)`，再取得现有书架索引锁，顺序与 M2 一致；示例、忙或不存在直接返回。
2. 占用内捕获磁盘最新作品、参数、当前分镜、剧本、设定库及必要状态，构造 `Review2WriteStore(source, episode_id)`；读取损坏时不覆盖。只允许修改目标集 `n5/<episodeId>.json` 与必要 `state.json`，`.pristine`、N4、原文、设置、调用记录只能读取。
3. 编辑/处理/删除交薄适配及 `save_board`；确认交 `confirm_review2`。格式、引用、占位、降级与过期裁决由核心负责；确认使用任务 2 抽出的行引用检查。核心返回拒绝或抛出可归类错误时丢弃暂存，索引也不更新。
4. 在暂存对象复用 `reopen_edited_boards`、`refresh_staleness` 形成与随后 GET 一致的状态；不改变审核 1、不改其他集正文、不自动重跑。构建并验证完整 `EpisodeSnapshot`，通过与 GET 相同的视图路径重算台词提示。确认结果与重算结果相同的提示只展示一次，保持原提示顺序；不把提示写入分镜或状态文件。
5. 用既有 `write_bundle` 整组发布目标分镜、实际变化的状态及作品索引时间；`storage._target` 仅增加正式 N5 文件的受限模式，不开放 `.pristine`/任意后缀。提交后仍持占用发布缓存；缓存发布失败不得把已提交写入误报成业务拒绝，失效后重读。

进程中断恢复沿用既有日志：提交标记前恢复旧组，标记后保留新组并清理日志。测试覆盖文件替换和恢复故障；不引入数据库或全应用审核锁。成功保存会让本集回到等待审核；即使普通镜头仍保留旧的镜头级状态，界面应以总览的集级状态判断是否确认，不能自行改 Python 的状态语义。

### 4.3 重新生成、覆盖清单与后续报价

- 分镜重生成使用 `estimateProject(projectId,{action:"rerun",key:"n5/E01"})`，其中集 ID 来自当前作品。报价里显示核心返回的模型、次数、预计/最多费用和 `humanChanges`；作者确认报价后才使用同一个 `quoteId` 调用 `startProjectJob`。不新增 `regenerateEpisode` 或直接调用 runner 的桌面后门。
- 有人工修改时，作者必须明确二次确认所列覆盖项，才传 `force:true`；否则不启动，后端即使被直接调用仍返回 `human_changes`。`force` 不能绕过作品占用、过期报价、审核 1、参数或密钥检查。重复确认沿用同一 `requestId`，不能因超时换 ID 另建任务。
- 清单继续来自核心：改过的镜头、已删除镜头，或读不出时保守的整集警告。它是相对最近 `.pristine` 的当前差异，可能包含删除后 `order` 改变的镜头；仅标记已处理/确认等状态变化不必然列入。服务端按第三节合同转换镜头标签并保留删除标记，界面展示清单并解释将替换本集分镜，不将其说成全部历史操作记录。只做显示适配，不改变覆盖项数量、顺序或是否需要 force；报价生成和启动复核必须使用同一函数，内容指纹校验仍保留，不能因中文标签恰好相同就接受过期报价。
- 生成成功才由原生成流程更新本集 N5 与新的 `.pristine`，回到等待审核；可能重新出现被删内容，但模型输出不保证恢复完全相同的旧镜头或编号。新编辑/删除接口不得改 `.pristine` 来压掉覆盖提醒。
- 剧本重跑仍是 `n4/<集号>` 的单独报价，不连带重生成 N5；只有实际依赖内容变化时由既有指纹判断 N5 过期。`keepArtifact` 复用核心免费保留检查，并按任务 2 补上 N5 的共用行引用检查；失效引用须返回 `unknown_line_id`，不能通过 keep 清过期来绕过，也不自动修复行号。用户明确决定不增加“禁止基于过期 N4 重跑 N5”的规则，其余过期行为保持现状。
- 确认本集不调用报价/模型、不创建任务。成功后刷新总览与过期状态；只有所有计划分镜已确认且无过期才完成。下次常规 `run` 报价只列尚缺或失败的 N4/N5，全部已存在则可能为 `nothing_to_run`；不能把“确认本集”写成一定又有下一段费用。
- 内容/状态发生变化后，旧报价由现有 `content_stamp` 复核拒绝。无实际变化时不人为创造“每点一次确认就永久撤销报价”的新规则。

## 五、逐项实施与提交停点

任务 1～5 已审查合入；任务 6 免费集成、新包与检查、正式页面代验均已完成并审查合入，M3 已于 2026-11-26 通过用户验收。第 6 步无保底素材和第 8 步获准例外保留；旧表单/重复处理维持现状，数据记录排在数据看板之前。

### 任务 1：四入口合同、DTO 与问题定位先行

**文件**：新增 `desktop/shared/review2-models.d.ts`、`server/review2_models.py`、`review2_targets.py`；修改 `desktop/shared/contracts.d.ts`、`server/dto.py`。新增 `tests/server/test_review2_contracts.py`、`test_review2_targets.py`，复用 M2 的 Python 真实 DTO 与 TypeScript 编译核对方式。

**接口**：消费现有 `EpisodeSnapshot/Issue`；交付 `ShotEditValues`、`M3API`、`Review2Target`，以及 `review2_issues(issues, episode_id, doc) -> list[Issue]`。具体字段白名单按第三节固定，M2 target 仍兼容。合同注释同时冻结读取时重算的台词提示，以及 `humanChanges:string[]` 的“第 N 场 · 镜 NN”/“（已删除）”显示语义；保持原返回形状，运行时适配在任务 4。

- [x] 先写合同用例：四方法参数、十个可编辑字段、角色/台词形状、枚举 camelCase、未知字段拒绝、M0～M2 无变更；只读字段不能从编辑请求进入正文。补合同示例确认台词提示仍在 `warnings:string[]`、中文覆盖项仍在 `humanChanges:string[]`，不新增前端业务判断或结构化解析要求。
- [x] 先写 `test_review2_targets_follow_current_shot`、`test_deleted_shot_targets_episode`、`test_unknown_line_targets_line_ids`、`test_unreadable_episode_has_no_guessed_shot`，覆盖占位嵌套字段、普通跨对象问题、重复 ID、集/场问题与无定位的服务错误。
- [x] 运行 `uv run pytest tests/server/test_review2_contracts.py tests/server/test_review2_targets.py -q`，确认因合同/转换缺失失败，再实现 DTO 和定位适配；不能把测试夹具错误算作能力缺失证据。
- [x] 重跑上述及 `test_review1_contracts.py`、`test_review1_targets.py`，在 `desktop/` 跑 `npm run typecheck`；确认旧 target、可选/null 字段兼容。此任务不注册 HTTP/IPC，preload 继续只声明实际已暴露的 M0/M1/M2 API，不伪装 M3 可调用。
- [x] 更新 devlog，提交“定义镜书 M3 分镜编辑合同与问题定位”，停审。审查合入后把已冻结合同交 Kimi；其页面对尚无运行时方法的环境保持只读，真实桥接留任务 5。

### 任务 2：单镜头核心适配与共用行引用检查

**文件**：新增 `server/review2_changes.py`、`pipeline/line_refs.py`、`tests/server/test_review2_changes.py`、`test_review2_fields.py`，后者放角色/台词映射用例；新增 `tests/pipeline/test_line_refs.py`，扩展 `test_edits.py`、`test_review.py`、`test_author_flows.py`、`test_runner.py`。修改 `pipeline/edits.py`、`review.py`、`runner.py` 复用同一检查；`episode_io.py` 的 Schema 和跨对象规则保持原样。

**接口**：`edit_episode_shot(store, episode_id, shot_id, values, source, config) -> list[ValidationIssue]`、`handle_episode_shot(store, episode_id, shot_id, source, config) -> list[ValidationIssue]`、`delete_episode_shot(store, episode_id, shot_id, source, config) -> list[ValidationIssue]`。目标不存在/歧义用统一的服务错误；核心问题原样交上层定位。新增纯函数 `check_line_refs(doc:EpisodeDocument, script:Script) -> list[ValidationIssue]`（`pipeline/line_refs.py`）：原样抽取 `save_board` 的已知剧本行集合与镜头引用检查，保留 `unknown_line_id`、`where=shot_id` 及错误含义，不读写文件。保存、确认和 N5 保留共用；确认在写入 approved 前、保留在更新指纹/清过期前检查，失败不发布成功状态，N4 保留分支不受影响。本项使用临时作品验证，尚不开放 HTTP。

- [x] 先写 `test_edit_reads_latest_and_preserves_other_shots`：页面取快照后另一个镜头被改，保存只改目标；保护 ID、行引用、服饰和台词元数据，验证角色默认值及既有台词顺序映射。
- [x] 先写 `test_handled_requires_explicit_action_and_no_placeholders`、`test_delete_preserves_ids_and_reorders_within_scene`、`test_last_shot_delete_is_rejected_without_writes`，覆盖普通保存不自动处理保底、占位字段定位、空场移除、剩余编号及原校验。
- [x] 先写 `test_save_rejects_missing_script_lines` 与格式/普通跨对象失败零写入、保底可存问题、旧作品警告保留/重算；按用户决定锁定少/多台词与重复处理的现状，不增加版本/条数冲突或幂等规则。
- [x] 先写 `test_confirm_review2_rejects_unknown_line_ids`、`test_keep_board_rejects_unknown_line_ids` 和 `test_line_refs_preserve_legacy_none`：即使分镜没有过期标记，悬空引用仍不能确认；keep 失败不能更新该分镜输入指纹或清掉过期标记；有效引用和旧作品 `line_ids=None` 保持通过，N4 保留行为不变。原保存回归须得到相同问题。增加基于过期但可读 N4 重跑 N5 的既有行为回归，确保没有新增禁令。
- [x] 运行 `uv run pytest tests/server/test_review2_changes.py tests/server/test_review2_fields.py tests/pipeline/test_line_refs.py tests/pipeline/test_review.py tests/pipeline/test_author_flows.py tests/pipeline/test_runner.py -q` 确认新适配缺失和两处校验缺口导致失败，再抽取纯检查并接入三处核心入口、实现最新目标映射；不在服务端复制检查，也不把重算放到 Electron。
- [x] 重跑上述新旧测试及 `tests/pipeline/test_edits.py`、`test_episode_io.py`；记录真实结果，更新日志并提交“接入单镜头操作并统一保存确认保留的行引用检查”，停审。

### 任务 3：分镜变更内存暂存、整组写入和恢复

**文件**：新增 `server/review2_store.py`；修改 `server/storage.py`，必要时只抽共享捕获/导出辅助，不改 M2 允许写入的范围。新增 `tests/server/test_review2_storage.py`、`test_review2_recovery.py`、`test_review2_storage_paths.py`。

**接口**：`Review2WriteStore(source:RunStore, episode_id:str)`、`changes()`；消费任务 2 和原 `confirm_review2`，继续调用 `write_bundle(root,changes)`。

- [x] 先写 `test_review2_buffer_never_writes_before_commit`、`test_rejected_approval_discards_staleness_changes`：比较作品全部文件及书架索引，确认失败连 state 都不变。
- [x] 先写白名单、路径和符号链接测试：只许目标正式 N5 和必要状态；其他集正文、`.pristine`、N4、调用记录、设置和原文不可写，`../` 或任意后缀不能穿过恢复路径。
- [x] 先写第二文件替换失败、提交标记前/后中断恢复测试；覆盖编辑、删除与确认，检查原分镜、状态、索引一致及 N4/原始分镜不被改动。
- [x] 运行 `uv run pytest tests/server/test_review2_storage.py tests/server/test_review2_recovery.py tests/server/test_review2_storage_paths.py -q`，确认失败后实现受限暂存和原恢复白名单扩展，不在流水线核心另建事务系统。
- [x] 重跑上述与 M2 存储/恢复及 `tests/server/test_project_recovery.py`，更新日志并提交“保证分镜审核变更整组保存与恢复”，停审。

### 任务 4：Python 写服务、确认及总览/报价联动

**文件**：新增 `server/review2_service.py`、`routes_review2.py`、`review2_errors.py`；修改 `server/app.py`、`snapshots.py`、`views/episode.py`、`labels.py`、`quotes.py`、`snapshot_checks.py`、`review2_changes.py` 及必要装配代码。新增 `tests/server/test_review2_http.py`、`test_review2_http_errors.py`、`test_review2_concurrency.py`、`test_review2_quote_flow.py`、`test_review2_labels.py`，回归 `tests/server/views/test_artifact_views.py`；更新旧分镜只读断言，保留示例与业务断言。

**接口**：`Review2Service.edit/handle/delete/approve` 返回 `EpisodeSnapshot`；从现有读取代码抽 `SnapshotService.episode_from(data:Captured, episode_id:str)`，GET 与写后响应共用同份构建逻辑。消费任务 1～3，按 4.2 的占用和发布顺序接通固定路由。读取可用剧集时复用 `dialogue_warnings(store, episode_id, doc)`，不要求先 approved 才显示；台词差异仍只是提示。新增 `human_change_labels(store:RunStore, key:str, changes:list[str], *, include_episode:bool=False) -> list[str]` 于 `server/labels.py`：从核心给定清单做显示映射，普通镜头查当前分镜，删除镜头查 `.pristine`，非镜头项保留现有 `display_change` 行为，多集报价的镜头项以 `include_episode=True` 加所属集中文前缀；不改 `human_changes` 核心判定。

- [x] 先写无密钥的“改一镜 → 重读 → 确认 → 总览已确认 → 再改回等待审核”，断言当前 `.pristine` 不变、人工改标记/删除列表与核心相同、其他集状态不被本次确认代替，模型工厂不能创建。
- [x] 先写保底/占位/坏文件/失效行/缺原始分镜的错误链路与定位；保存、确认及 GET 共用台词提示计算，不能变成硬拒绝；所有四个写入口拒绝时全文件与索引逐字节不变。确认/保留接口同时验证任务 2 的 `unknown_line_id`，不得在服务层绕过共用检查。
- [x] **用户补充（2026-11-24，任务 1 审查后）**：先写 `test_edit_request_validation_errors_target_shot_fields`：作者可编辑字段在请求格式校验阶段被拒绝（例如一句话内容 `summary` 超过 30 字、必填字段为空、`durationSec` 小于 1 秒），也必须返回 `{section:"shot",episodeId,shotId,field}` 和对应中文说明，让页面聚焦；不能只回无定位的 `invalid_parameter`。复用 DTO 校验位置和现有中文转换；在作品占用下只读核对当前目标唯一性，将合法路径参数与公开字段白名单映射到 target，不要求整份 values 已能通过 DTO；不解析 message、不回显请求值或内部异常，已删除/重复/未知或不可靠参数继续安全退回。覆盖真实 HTTP 拒绝响应、camelCase/嵌套字段及全文件零写入；任务 4 一并实现，本轮任务 2 仅记入计划。
- [x] **用户补充（2026-11-24，任务 2 审查后）**：先写桌面中文问题文案回归，覆盖 `confirm_review2` 与 `handle_episode_shot` 的占位和需人工处理问题。占位类统一为“这里还是【待人工补充】，请补充内容后再确认”，需人工处理类提示“请补全内容后点‘标记为已处理’”；具体字段仅由 `{section:"shot",episodeId,shotId,field}` 定位，message 不展示英文字段路径，也不提示把 `status` 改为 `draft`。**改写放在服务层**（`review2_errors.py` 与问题转换出口）：桌面需要按钮动作，CLI 用户仍需要核心的文件字段与状态操作说明；不改核心校验、错误码或命令行行为，避免让命令行用户寻找不存在的按钮。按结构化 code 与已解析的字段定位映射，不解析或替换原始 message 字符串、不改作者正文；写失败、确认结果及读取快照的问题统一经过同一适配，回归验证中文 message 与准确 target 同时保留。任务 4 实施，本轮任务 3 仅记录。
- [x] 先写 `test_dialogue_warnings_survive_snapshot_refresh_without_writes`：待审核与已确认集都现场重算，改台词后提示随之变化，改回与剧本一致后消失；重开快照仍有相应提示、确认响应不重复，读取前后产物/state/调用记录不变；旧作品提示保留，缺文件/坏文件继续走已有不可用或错误语义。
- [x] 先写四入口与运行/参数修改的同作品互斥、示例拒写、其他作品可操作、并发 GET 仅见旧或新完整快照，以及缓存发布异常不误报已提交结果。
- [x] 先写 `test_episode_approval_updates_overview_and_next_quote`、`test_episode_edit_invalidates_old_rerun_quote`：有缺失集时只报真实待生成单元，全有产物则如实无可运行项；变更后旧报价拒绝且零调用，不假定每次确认必有新费用。
- [x] 先写 `test_rerun_keeps_quote_force_and_human_changes_binding`：改镜和删镜都进覆盖清单；无报价、未确认覆盖、旧报价、审核 1 失效及忙作品不能创建模型任务；假模型重生成仍只替换目标集。keep 额外验证任务 2 的共用行引用检查；保留用户明确不加的过期 N4 重跑禁令边界。
- [x] 先写 `test_human_changes_use_current_and_pristine_shot_labels`、`test_quote_label_mapping_is_stable_at_confirmation`：当前镜头标签如“第 1 场 · 镜 02”，删除项依据原始场数组序号/镜头顺序并带“（已删除）”；删空前一场后当前 `sceneNo` 顺延仍与界面一致，不取 `scene.order` 或 ID 后缀。补多集标签区分、不足两位补零、更长编号不截断，ID 不作展示。映射失败或编号歧义时返回安全中文整集提示，不漏掉覆盖项；现有非镜头提示不变。未变作品报价与启动复核清单完全一致；报价后删镜、重排、改当前或原始分镜，即使中文标签恰好相同仍因指纹变化拒绝，force 不能绕过。
- [x] 运行 `uv run pytest tests/server/test_review2_http.py tests/server/test_review2_http_errors.py tests/server/test_review2_concurrency.py tests/server/test_review2_quote_flow.py tests/server/test_review2_labels.py tests/server/views/test_artifact_views.py -q` 确认新入口/显示能力缺失失败，再实施服务、读取时提示重算和同一报价标签适配。重跑上述及 `test_server_quotes.py`、`test_jobs.py`、`test_snapshot_http.py`、`tests/pipeline/test_author_flows.py`、`test_runner.py`；更新日志并提交“开放分镜写服务并补齐持续提示与中文覆盖清单”，停审。

**实施与复核补记**：覆盖清单遇到非规范 ID、同场镜号重复或无法定位时保留每项并退回中文整集提示；多集前缀统计报价中所有 N4/N5 集号。服务拒绝正式分镜/原始副本正文错集；文件检查在状态刷新前拒绝本集或其他集的剧本错集，避免泄漏内部异常。失败定位使用本次候选，另用删除首镜后的位置诊断验证下标移动。历史 `ShotCard.issues` 字符串保留，当前占位/需处理提示按结构化状态现场生成；不解析历史字符串或改作者正文。

### 任务 5：Electron 固定桥接与现有重生成通路

**文件**：新增 `desktop/electron/review2-input.ts`、`review2-ipc.ts`；修改 `main.ts`、`preload.cts`、`backend-http.ts`、`backend-dto.ts`、`backend-read-dto.ts`、`dto-schema.ts`；新增 `desktop/tests/review2-ipc.test.mjs` 和夹具，扩展既有 HTTP/DTO 测试。更新 Codex 所属 `desktop/tests/smoke/window.test.mjs` 的真实 preload 方法清单。

**接口**：交付四个 `window.jingshu` 方法；保留原 `estimateProject/startProjectJob/getJob/watchJob/stopJob/keepArtifact`，不再建第二套重生成或费用入口。

- [x] 先写四方法完整往返与 target 白名单用例，覆盖 M2/M3 联合、嵌套字段、安全整数下标、只读示例、项目忙、缺镜头和文件损坏，确认错误不会被丢失或伪装成功。
- [x] 先写子框架、额外参数、未知字段、任意路径/URL、稀疏数组与非有限数拒绝测试；只验证传输形状，业务交 Python。四写接口不准备付费会话，不读取模型密钥，不自动报价或启动。
- [x] 先写既有报价与任务桥接回归：覆盖清单原样保留、二次确认才传 force、报价变化重新确认、同一次确认复用 requestId；超时不自动重发写请求。
- [x] 在 `desktop/` 运行 `npm test` 观察新增方法/路由失败后接通；方法暴露、HTTP 白名单、响应解码和窗口清单一起更新，不再漏补真实 preload 清单。
- [x] 运行 `npm test`、`npm run typecheck`，以及 Python 合同/定位定向；记录真实总数，更新日志并提交“接通镜书 M3 分镜编辑确认桥接”，停审。页面按钮、问题聚焦和覆盖二次确认仍由 Kimi 实现并走查。

- [x] 按用户本轮补充，在开发构建后运行完整 `npm run test:smoke`；真实窗口校验全部 preload 方法清单，并通过四个写方法调用只读示例，核对主进程注册、HTTP 通路、中文拒绝与既有 target 省略语义。没有新增任务 6 的可写作品联合验收或打包。

### 任务 6：免费集成、新包及代跑验收

**前提与文件**：任务 1～5 及 Kimi M3 页面均已审查合入；验收素材留到本任务再由用户决定，不阻塞此前五项。新增 `desktop/tests/smoke/m3-bridge.test.mjs`，扩展 `desktop/tests/packaging/app.test.mjs` 及必要隔离夹具；现有 `local-model.mjs` 只预置 N1～N3，若需假供应商重生成，扩为可配置 N4/N5 回复并保留旧默认。授权实施本任务时再更新 `desktop/ACCEPTANCE.md`、本计划和 devlog。

**历史授权限制（2026-11-24，已按下条继续）**：当时只做免费集成与旧 M2 包负向验证，不重包、不改 ACCEPTANCE；证据保留。

**前轮 #126 授权（2026-11-25）**：同步已审查 main（含 `d368936`），重包、原样包正向验证、更新 ACCEPTANCE、只读检查验收作品，素材就绪后无密钥真实页面代验；素材未就绪则不执行代验。前轮已完成免费检查并提交，随后经 Claude 审查合入。

**前轮 #127 授权（2026-11-25，已完成）**：先快进 main `5ae9b90`，只读复核用户已生成的三集及调用费用，核对新包三项指纹，然后在隔离副本按 ACCEPTANCE 九步真实页面代验。仅第 8 步获准在全部模型地址逐个改为本机后，设置虚构密钥查看覆盖清单，返回报价取消并移除密钥。当轮更新三文档提交停审，用户验收保持未勾；`45abb18` 现已通过 Claude 审查并合入。

**本轮 #128 授权（2026-11-26）**：用户已查看截图和结果表并判定 M3 通过，Claude 已核对证据。快进 `main ece912d` 后，仅更新 ACCEPTANCE、devlog 和本计划，勾用户验收并保留代验例外及遗留事项；不改代码、不重包、不调用模型、不开始 M4，提交后停审、不推送。

- [x] 先写假模型/隔离目录的开发与原样包集成断言，覆盖编辑、处理保底、删除、确认、问题 target 和报价/force；以旧包或缺能力变体验证断言确能发现问题，不只证明窗口能启动。
- [x] 配合 Kimi 完成真实页面走查：`ce8efd2`、`dfaf8ea`、`d368936` 已审查合入，覆盖镜头卡片/胶片带/时间线、保存与定位、保底、删除确认及覆盖二次确认；前轮 #126 完整界面冒烟通过。当前页面无网格/胶片带切换控件，不把该切换记为通过。该项是 Kimi 的隔离走查，不代替下方正式素材代验。
- [x] 运行 `npm run build` 后运行完整 `npm run test:smoke`；并运行 Python 全量 `uv run pytest -q`、`npm test`、`npm run typecheck`、`uv run ruff check .`、`uv run ruff format --check .`。Python/ruff 在仓库根，npm 在 `desktop/`；记录每套实际通过、失败、跳过和退出码，不能用定向冒烟替代完整冒烟。
- [x] 按已审查的新基线 `859e4f3` 执行 `npm run package:mac`，再 `npm run test:e2e`，13 通过、0 失败、0 跳过；核对原样 DMG、包内 `app.asar`、后端的大小/SHA-256，与 ACCEPTANCE 源码基线一致。已包含 Kimi 两轮补修，M3 正向及 M2 回归均通过。
- [x] **正式无密钥页面代验完成**：用户 验收作品三集已就绪，按 ACCEPTANCE 九步真实点击，8 步通过、0 失败，第 6 步保底素材不适用；第 8 步按批准采用虚构密钥加本机地址例外。每步截图、中文结果表、原作品与索引代跑前/中/后三次一致指纹、0 模型请求/0 元均已留证。27 图与脚本留在忽略目录 `desktop/test-results/m3-acceptance/`，不提交；没有直接调用 `window.jingshu` 代替点击。
- [x] **用户验收**：用户于 2026-11-26 查看 Codex 正式代验截图和结果表后，明确判定 M3「分镜工作台」通过；Claude 已核对证据。第 6 步无保底素材未执行，第 8 步虚构密钥加本机地址例外保留，不据此声称真实模型生成质量达标。
- [x] 更新开发与验收记录并按本轮授权提交停审；正式代验与用户验收均完成，保留两处例外和遗留事项，不自动开始 M4 或付费运行。

**2026-11-25 前轮 #126 收尾实测（本轮未重复）**：原样包 13/13（34.83 秒）、完整冒烟 20/20（57.47 秒）、Python 全量 1475/1475（51.90 秒）、Node 123/123（1.29 秒），均 0 失败、0 跳过、退出 0；独立 typecheck、ruff check、254 文件格式检查退出 0。首轮沙箱内 DMG 创建报“设备未配置”、退出 1；允许系统磁盘映像操作后同一命令成功，未修改应用代码。原未提交交接已备份/恢复，历史证据及未跟踪校准材料保留。

**正式代验结果与保留限制（2026-11-25）**：用户自行生成后，test 共45文件、E01～E03分别9/9/16镜、均等待审核点2；无保底素材，引用既有M3原样包免费集成和Kimi ce8efd2已审查真实后端走查补充。隔离副本完成编辑、定位、新增角色、删镜、确认和报价取消，E01已确认、E02/E03仍待审核。原作品与原索引代跑前/中/后三次完全一致，23份调用文件不变、数据根jobs无任务、监听器0模型请求、0元。无密钥“下一步”禁用问题仍待评估；用户允许仅第8步逐一把所有模型地址改为127.0.0.1后，用模拟存储虚构密钥真实点击清单，返回报价并取消，再移除密钥并报价验证后端无密钥。未改Kimi文件、未执行重生成。前轮“23文件、未生成”的停点保留在devlog #126，本轮已继续。

### 任务 6 打包前补修：参数限制的中文提示（2026-11-24）

用户授权基线为 `main 7e8691e`（已包含 Codex 免费集成 `9a308f6` 和 Kimi 真实走查 `ce8efd2`）；本轮只改 Python 错误提示、对应测试、devlog 和本计划。Kimi 的面板定位滚动与卡片关键帧布局问题另行修复，不改合同、Electron、界面、ACCEPTANCE 或安装包。

- [x] 先以 M3 一句话内容超 30 字、关键帧画面描述为空、时长小于 1 秒复现通用提示；M2 角色/场景必填为空各一例，并覆盖分集梗概 150 字与列表下限，保持原 target 和拒绝零写入断言。
- [x] 为字符串长短、集合长短、数值含等号上下界及严格上界补具体中文；限制只取 Schema 错误 ctx 的对应数值键，拒绝字符串、布尔、非有限数等无效限制，不使用 input、msg、其他 ctx 或字段英文名。DTO 校验保留上下文但继续禁回显输入。只显示该条错误实际提供的边界，不猜另一端范围。
- [x] 核对 M1/M2 既有中文断言；如须变更逐条记入 devlog，不降低强度。运行定向、Python 全量、ruff check、ruff format --check；桥接消费到变化提示时构建后运行完整 smoke，记录通过/失败/跳过与退出码。
- [x] 更新 devlog 与计划结果并按授权提交，停等 Claude 审查；本轮不重包、不改 ACCEPTANCE、不调用真实模型，M3 尚未验收。

## 六、旧断言、新测试与审查重点

| 要求 | 保留的既有测试依据 | 新覆盖 |
|---|---|---|
| 保存与引用、提示 | `test_save_board_rejects_unknown_line_ids`、`test_save_board_recomputes_warnings`、旧作品提示保留测试（`tests/pipeline/test_edits.py`） | 任务 2 共用行引用检查及保存/确认/保留回归；任务 4 写入口与字段定位 |
| 处理保底、删除 | `test_mark_handled_and_delete_shot`、`test_delete_last_shot_removes_scene`（`test_edits.py`） | 任务 2 删最后一镜拒绝、编号与显式处理；任务 6 页面实操 |
| 确认与人工改动 | `test_confirm_review2_marks_hand_edited_shots`、拒绝保底/占位、台词对比及坏文件测试（`test_review.py`） | 任务 3 失败含状态零写；任务 4 快照警告与总览；任务 5 定位保留 |
| 过期、重开、保留 | `test_stale_board_cannot_be_approved`、`test_editing_approved_board_reopens_review`、`test_keep_warns_when_dialogue_differs_from_script`（`test_author_flows.py`） | 任务 2/4 验证失效行不能经 keep 绕过；过期 N4 重跑仍维持旧行为 |
| 报价与覆盖 | `test_rerun_binds_human_changes_and_force_cannot_bypass_changes`、`test_pristine_change_invalidates_rerun_quote`（`test_server_quotes.py`）、`test_rerun_asks_for_cost_first`（`test_author_flows.py`） | 任务 4 中文镜号、删除标记、标签与报价复核一致；任务 5 force 不绕过复核；任务 6 页面二次确认 |

五项重点都有对应任务，不留给最终手工碰运气：①旧页面保存不能覆盖其他镜头（任务 2）；②处理/确认失败不能留下提前刷新的 state（任务 3）；③运行任务与审核抢占同作品、示例拒写（任务 4）；④缺镜头、坏文件、失效行和字段问题准确区分，无法定位不猜（任务 1、4、5）；⑤报价后又发生改动或删除，force 不能强行复用旧报价（任务 4、5）。原全量测试数仅是 M2 历史数据，本计划不预填 M3 通过数量。

## 七、代跑验收与费用方案（验收作品三集正式代验完成，M3 已验收）

用户已决定由 Codex 代跑里程碑验收，用户看截图和结果表拍板。M3 的规定终点仍是“完整审完一集并确认”。2026-11-25 用户自行生成验收作品三集后，Codex 已在原样新包隔离副本完成正式页面代验，完整审阅并确认第1集；结果为8步通过、0失败、第6步无保底素材。除用户批准的第8步虚构密钥加本机地址例外外均无密钥。用户于 2026-11-26 查看这些截图和结果表后判定 M3 通过，Claude 已核对证据；两处例外照原样保留。

下表保留 2026-11-24 的历史方案比较：本轮已选定用户自行生成 验收作品三集，假模型备选未选用，不再作为当前待决定事项。

| 历史素材方式 | 准备与费用 | 分工与验证边界 |
|---|---|---|
| 已选定：自己生成全部 3 集，再由 Codex 复制代验 | 用户在自己的镜书里对验收作品点击“往下运行”，查看并确认当时报价后生成全部 3 集剧本和分镜。上次三集合计预计 **0.22 元**、最多 **0.81 元**，仅作历史参考，实际以届时报价与完成情况为准，不是本轮固定预算 | 用户负责付费生成及自己的密钥操作；Codex 不接触密钥、不操作用户原作品生成。用户完成后，Codex 按 M2 方式只读复制作品，在新包隔离副本中不放密钥代验，所有验收修改只发生在副本 |
| 未选用的免费备选：假模型隔离素材 | 复用现有 Python 假模型与夹具生成隔离素材；外部模型调用 **0 次、0 元**。本机假响应可能带测试 tokens/虚构估算，报告单独说明 | 可覆盖编辑、占位、保底、删除、确认及重生成保护，不证明真实模型质量或供应商账单；本轮仅用于免费自动化，不代替用户指定的正式验收素材 |

原版“Codex 在隔离副本中依次付费生成一集 N4/N5”的准备方案不再作为本计划安排。无论任务 6 选哪种素材，Codex 均不读取、复制、配置或移除用户的真实密钥，也不访问真实钥匙串；正式代验进程不继承真实密钥环境变量。免费自动化可以使用隔离的本机假供应商验证任务执行，不访问真实模型服务。

计划中的页面验收步骤：

1. 用户确定素材且准备完成后，核对新 DMG、`app.asar`、后端三个指纹；把 `desktop/release/mac-arm64/镜书.app` 按 `test:e2e` 的隔离办法复制运行，不改包内文件。复制用户作品时仅取作品与必要书架条目，不复制 `secrets/`、外观或全局用户配置。以用户生成结束后的原作品为本次比对基线，代跑前、代跑中、代跑后三次核对全部文件路径、大小、SHA-256 与原书架索引；不沿用 M2 的 23 文件数量。若仅用另建的假模型作品，明确记“未复制或访问用户作品”，不编造比对记录。
2. 通过界面进入选定集，逐镜查看卡片/胶片带、时间线、提示和追溯到剧本/原文。对一镜修改合法内容、时长和原有台词文字，保存后重读验证；确认其他镜头保留、总览回到等待审核，台词差异提示刷新后仍显示且不作为硬拒绝。
3. 在隔离素材留占位后保存并确认，看到中文拒绝且能点击定位字段；改回有效内容。若有保底镜头，明确点击标记已处理，验证仍有占位时拒绝、补全后可处理。真实素材没有保底则如实记该子场景无素材，以免费集成证据补充，不额外付费制造。
4. 删除一镜并核对剩余序号、空场处理和已删除清单；完整查看本集剩余镜头并确认，检查本集与镜头审核状态、刷新后仍保留的台词提示、总览与下一步报价。删空全集用免费夹具验证；不得为制造验收场景改用户原作品。
5. 查看本集重生成报价，要求核对“第 N 场 · 镜 NN”的修改项、带“（已删除）”的删除项和覆盖二次确认；不确认真实运行，取消后内容与调用记录不变。当前基线无密钥时禁用“下一步：核对覆盖内容”，该限制仍待Claude/Kimi评估、用户决定暂不改。按本轮批准的第8步例外，先把隔离副本每个模型地址改为127.0.0.1并逐一核对，再在模拟存储放明显虚构密钥；页面查看报价和中文覆盖清单后，返回报价并取消，绝不点击确认覆盖运行。随后移除虚构密钥，再报价核对后端也恢复无密钥，再继续示例只读。正式页面清单本轮已覆盖，但不能写成“已验证 force 执行”。执行后的覆盖/过期/重审用本机假供应商免费集成证明。用户若想真实演示重生成，须自己另行查看和确认当时报价，不包含在此次生成 3 集素材的范围里，Codex 仍不接触密钥。

每步至少一张图，结果表固定列“步骤 / 预期 / 实际 / 是否通过”，注明跳过及理由。报告分开记录**用户此前生成素材**与**Codex 正式代验**：素材费用按可核对的实际调用记录/用户结果如实说明，缺数据就记未知，不能用“代验 0 元”掩盖已发生的生成费用；Codex 代验新增模型调用应为 **0 次、0 元**。同时给出原作品与索引三次一致结论，证据存忽略目录 `desktop/test-results/m3-acceptance/`，截图和临时脚本不提交，用户看结果拍板后才标 M3 已验收。


**本次费用核对**：用户生成N4/N5共7条调用记录、按用量估算0.111422元（N5/E03含一次invalid_json重试）；全作品历史12次、估算0.233649元，summary不重复计数，供应商实扣未知，网络失败重试未逐笔记录。代验新增模型请求0次、费用0元；报价页预计0.05元、最多0.19元只查看未运行。完整九步结果与素材限制见 `desktop/ACCEPTANCE.md` M3节，本机证据 `desktop/test-results/m3-acceptance/结果表.md` 及 `final-audit.json`；27张截图、应用和终检退出0。三阶段原作品45文件与原索引一致，虚构密钥已移除。前轮完整验证结果沿用本计划任务6记录，本轮不重复执行。

## 八、用户已决定事项与保留待办

### 8.1 用户决定（2026-11-24）及任务归属

| 原待决定事项 | 用户决定 | 计划落点 |
|---|---|---|
| 验收素材 | 留到任务 6 再定；倾向由用户自己在镜书里按当时报价把验收作品全部 3 集生成完，Codex 用无密钥只读副本代验，完全不接触用户密钥 | 第七节、任务 6；当前不选择、不运行，也不要求任务 1 前决定 |
| 失效剧本行引用 | **补齐**：从 `save_board` 抽共用函数，让保存、`confirm_review2`、N5 的 keep 共用并加核心回归；**不加**“禁止基于过期 N4 重跑 N5” | 任务 2 抽取和核心回归，任务 4 验证服务接入，任务 1 继续沿用 `unknown_line_id` 与 `lineIds` target |
| 旧表单/版本与重复处理 | **不做版本保护**，维持旧台词映射行为；重新生成后 Kimi 刷新表单。重复 `mark_handled` 也维持现状，不增加幂等或新拒绝条件 | 第三节合同说明、任务 2 既有行为回归及 Kimi 接入交接 |
| 显示补齐 | **都做**：读取时复用 `dialogue_warnings` 重算，刷新后仍显示，不落盘；服务端把镜头覆盖项映射成“第 N 场 · 镜 NN”，不改核心差异判定，补报价一致性测试 | 任务 1 写合同说明，任务 4 实现和验证；任务 5 原样传递 |
| 作者修改次数、网络重试记录 | **本次不做**；另列“数据记录”任务，安排在数据看板之前 | 8.2～8.3 保留评估与后续任务依赖；不进入 M3 六项任务，不改变当前调用或作品日志格式 |

以上是本版修订的依据，**“已决定做”不代表“已实现”**。验收素材已由用户选定并自行生成，正式代验已完成，用户于 2026-11-26 拍板通过 M3；遗留问题仍如实保留，不能以本表授权任意扩展。

### 8.2 后续“数据记录”任务：作者修改次数

**排期决定：M3 不做，数据看板之前单独做。** 当前 `mark_human_edits/deleted_shots` 只表示相对最近一次生成的差异，不是累计修改次数；已有人工标记可能保留，删镜顺序变化也参与比较，重新生成会替换 `.pristine`。历史编辑过程无法从最终文件补回，缺记录不能记成 0。

后续任务先确定计数口径，再设计采集：建议区分成功且实际变更的保存、处理、删除与确认、失败、取消、重复无变更；一次保存多个字段如何计数、重生成后是否累计、保留期限和删除策略尚需该任务确认。最小元数据可包括操作 ID、时间、作品/集/镜头、动作与字段名，不记录正文或密钥。事件若要可靠，需和分镜/state/索引同事务并做恢复、去重及旧作品兼容，不能成功后随意追加。

代价是新的持久化与恢复测试，收益是看板能展示自采集开始后的真实频次。应用外手改和旧 CLI 历史不能补成已记录事件。本轮只记录后续任务依赖，不增加事件文件、统计字段或界面。

### 8.3 后续“数据记录”任务：网络重试次数

**与作者修改次数同属后续独立任务，排在数据看板之前，本次不实施。** 当前 `OpenAICompatClient.complete` 对连接/超时、限流、5xx 做退避，默认最多额外 3 次，SDK 自带重试关闭。`MeteredLLM` 只在成功响应后记 tokens/费用；节点 attempts 是内容校验/修复尝试，不能当网络重试次数，成功前短暂失败和终局失败也未完整落盘。

后续采集应在统一模型适配入口计实际额外发出的网络尝试（不含首次），成功与失败都记录，关联逻辑调用/任务，覆盖耗尽、不可重试错误、重启/重复写和历史兼容。仅给成功响应加一个数字会漏掉失败；未知用量请求不能写成“供应商收费 0 元”。只记录错误类别、尝试序号、耗时等安全元数据，不存请求正文、响应原文或鉴权信息。

这会涉及失败记录、持久化与可能的 DTO/IPC/读模型改动，优点是能区分网络不稳定和内容修复。后续看板必须区分两种次数并把历史缺项标为“未记录”。本次不改重试策略、日志格式或费用算法，也不开始数据看板。

当前停点（2026-11-26）：**M3 ✅ 已验收**。用户查看 27 张代验截图和结果表后拍板，Claude 已核对证据并合入 `45abb18`；本轮同步 main `ece912d` 后只做三文档收尾，正式代验与用户验收均已勾。第 6 步无保底素材未执行、第 8 步虚构密钥加本机地址例外保留；覆盖清单访问限制、N5 生成质量、卡片底部标记滚动取舍等遗留见 devlog。M4「导出与评测页」未开始，“数据记录”排在数据看板之前。提交后停等 Claude 审查，不推送、不调用模型。
