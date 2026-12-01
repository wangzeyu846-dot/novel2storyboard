# 核心流水线实现计划

> **给执行者（AI 或人）**：按任务顺序逐个执行，每个任务先写测试、确认失败、再实现、确认通过，然后单独提交。每完成一个任务，更新 `docs/devlog.md`。开工前必须先读完“设计依据”里的两份文档。

**目标**：实现从“几章小说文本”到“每集一份分镜文件 + 一份设定库”的命令行流水线，包含两个审核点。

**架构**：新增 `pipeline` 包。每个模型节点由“Prompt 文件 + 草稿数据模型 + 检查函数 + 降级函数 + 组装函数”组成，共用同一段“反馈 → 重试 → 降级”循环。所有产物、调用记录、状态都存进运行目录；是否过期通过重新计算“节点实际读入内容的指纹”来判断。模型调用走统一接口，测试全部使用不联网的假模型。

**技术栈**：Python 3.12、Pydantic v2、`openai`（调用库）、`python-dotenv`、标准库 `tomllib` 和 `argparse`、pytest、ruff。

**设计依据**：
- [docs/specs/2026-11-16-pipeline-nodes-design.md](../specs/2026-11-16-pipeline-nodes-design.md)（下文称“设计文档”，各节点的规则以它为准，本计划不重复抄写）
- [docs/specs/2026-11-16-storyboard-schema-design.md](../specs/2026-11-16-storyboard-schema-design.md)

**不在本计划范围内**：审核界面、评测、对照组、并行调用、真实模型的调用测试（只提供手动脚本，运行前需用户同意）。

## 全局约束

- 所有面向作者或模型的文字用中文。
- 所有草稿数据模型继承 `StrictModel`（拒绝未定义的字段）。草稿里**不得出现**编号、状态、`issues`、`edited_by_human`、格式版本号这些字段。
- 所有中间产物带 `format_version: Literal["0.1"]`。
- 所有模型调用都经过 `LLMClient` 接口；节点代码不得直接 import `openai`。
- 自动化测试不联网、不读取真实密钥。
- Prompt 放在 `src/novel2storyboard/prompts/` 下的独立文件里，首行为 `<!-- version: N -->`。
- 默认值：内容重试 2 次；网络重试 3 次；反馈最多 20 条；单次运行费用上限 10 元；单句台词上限为 `min(30, 单镜头时长上限 × 4)`。
- 占位文字统一用分镜格式模块的 `PLACEHOLDER`（“【待人工补充】”）。
- 每个模型节点都提供一个 `n{序号}_input(...) -> dict` 函数，返回“这个节点实际读入的内容”。它有两个用途：填进 Prompt，以及计算输入指纹来判断是否过期。节点不得读取这个字典以外的上游内容。
- 单个源代码文件不超过 300 行；函数只做一件事。
- 每个任务结束时 `uv run pytest` 和 `uv run ruff check .` 必须全部通过。
- 提交身份：`git -c user.name=wangzeyu846-dot -c user.email=wangzeyu846-dot@users.noreply.github.com commit`，提交信息用中文。

## 审查重点

设计文档没有逐一写明、但最可能出问题的情况。每一条都在对应任务里有测试：

1. **模型用代码围栏包住 JSON，或在 JSON 前后加了说明文字**：能剥离围栏正常解析；剥离不了时给出明确的中文原因（Task 1）。
2. **原文文件的各种形态**：没有章节标题、第一个标题之前有内容、Windows 换行、全角空格缩进、空文件（Task 5）。
3. **运行中途网络失败**：节点状态记为失败并说明原因；再次运行时从这个节点继续，已完成的节点不重新调用模型（Task 12）。
4. **费用超过上限**：立即停下，已完成的产物全部保留，状态里写明原因（Task 12）。
5. **作者把草稿文件改坏了**（JSON 语法错误、删掉必填字段）：确认命令列出中文问题并拒绝，不崩溃（Task 11）。

---

## 文件结构

```
src/novel2storyboard/
├── schema/                    # 已有。Task 1 做三处改动，新增 feedback.py
├── prompts/                   # n1.md … n5.md
└── pipeline/
    ├── config.py              # 配置（TOML）：模型、各节点用哪个模型、重试次数、单集参数、费用上限
    ├── llm.py                 # LLMClient 接口、假模型、OpenAI 兼容客户端、费用计算
    ├── repair.py              # “反馈 → 重试 → 降级”循环
    ├── store.py               # 运行目录：产物、调用记录、状态、指纹、过期标记
    ├── episode_io.py          # 唯一的“保存分镜”函数
    ├── review.py              # 两个审核点的确认、人工改动检测、占位文字扫描
    ├── runner.py              # 编排、费用估算、过期判断、重跑
    ├── cli.py                 # 命令行入口
    └── nodes/
        ├── n0_preprocess.py   # 切章、切段、编号
        ├── n1_understand.py   # 章节理解
        ├── n2_bible.py        # 设定库合并
        ├── n3_plan.py         # 剧情压缩与分集
        ├── n4_script.py       # 剧本化
        ├── n5_storyboard.py   # 分镜拆解：草稿模型 + 引用关系检查
        └── n6_assemble.py     # 组装成分镜文件 + 降级
n2s.example.toml               # 配置示例（DeepSeek 两档模型）
.env.example                   # 只写变量名
tests/pipeline/…               # 与源文件一一对应
tests/fixtures/pipeline/…      # 小段原文、各节点的示例模型输出
```

每个节点文件包含四样东西：草稿数据模型、正式输出的数据模型、`check_*`、`assemble_*`、`fallback_*`，以及把它们串起来的 `run_n*`。

---

### Task 1：分镜格式模块的三处改动

**文件**：修改 `schema/common.py`、`schema/parse.py`、`schema/validate.py`、`schema/__init__.py`；新建 `schema/feedback.py`、`tests/schema/test_feedback.py`；修改 `tests/schema/test_parse.py`。

**接口**（产出）：
- `common.ValidationIssue`：从 `parse.py` 原样移过来，其余文件改为从 `common` 导入。
- `parse.parse_json_as(model_cls: type[T], text: str) -> tuple[T | None, list[ValidationIssue]]`：现有逻辑的通用版。`parse_episode_json(text)` 改为 `parse_json_as(EpisodeDocument, text)`。
- 解析前先剥离**一层**首尾的代码围栏（```` ``` ```` 或 ```` ```json ````）。剥离后仍不是 JSON 时，`invalid_json` 的说明末尾追加“请只输出 JSON 本身，不要加代码围栏或解释文字”。
- `feedback.format_issues(issues: Sequence[ValidationIssue], limit: int = 20) -> str`：每条一行，格式为 `- 位置：说明`；位置为空时写“整体”；超过 `limit` 时最后一行为“……另有 N 条问题没有列出，请一并检查同类问题”。

**测试**：
- `test_parse_json_as_works_for_any_model`：用一个临时的 `StrictModel` 子类，缺字段时返回 `missing_field`，位置正确。
- `test_code_fence_is_stripped`：```` ```json\n{…}\n``` ```` 形式的示例剧集能解析成功。
- `test_text_around_json_gets_clear_hint`：`"好的，结果如下：{…}"` 返回 `invalid_json`，说明里含“不要加代码围栏或解释文字”。
- `test_format_issues_lines`：两条问题输出两行；位置为空的一条以“- 整体：”开头。
- `test_format_issues_respects_limit`：25 条、`limit=20` 时共 21 行，最后一行含“另有 5 条”。
- 现有 128 个测试全部通过（验证移动没有破坏导入）。

---

### Task 2：配置与模型调用

**文件**：新建 `pipeline/__init__.py`、`pipeline/config.py`、`pipeline/llm.py`、`n2s.example.toml`、`.env.example`、`tests/pipeline/test_config.py`、`tests/pipeline/test_llm.py`。

**步骤 0**：`uv add openai python-dotenv`（用户已同意，ADR-011）。

**接口**（产出）：
```python
# config.py
class ModelSpec(StrictModel):
    name: str            # 发给接口的模型名
    base_url: str
    api_key_env: str     # 存放密钥的环境变量名
    input_price: float   # 元 / 百万 tokens
    output_price: float
class NodeSettings(StrictModel):
    model: str           # models 里的键
    temperature: float = 0.7
    max_output_tokens: int = 8000
class EpisodeTargets(StrictModel):
    duration_sec: tuple[int, int] = (60, 90)
    shots: tuple[int, int] = (15, 20)
    dialogue_chars: tuple[int, int] = (150, 250)
    source_chars: tuple[int, int] = (1000, 1500)
    max_line_chars: int = 30
class PipelineConfig(StrictModel):
    models: dict[str, ModelSpec]
    nodes: dict[str, NodeSettings]     # 键必须恰好是 n1、n2、n3、n4、n5
    max_repair_retries: int = 2
    max_network_retries: int = 3
    max_feedback_issues: int = 20
    max_cost_per_run: float = 10.0
    targets: EpisodeTargets = EpisodeTargets()
def load_config(path: Path) -> PipelineConfig     # 读 TOML；出错时抛 ConfigError，信息为中文

# llm.py
@dataclass(frozen=True)
class LLMResponse: text: str; input_tokens: int; output_tokens: int; model: str; seconds: float
class LLMError(Exception): ...                      # 网络重试用尽
class LLMClient(Protocol):
    def complete(self, node: str, messages: list[dict[str, str]]) -> LLMResponse: ...
class FakeLLM:                                      # 测试用
    def __init__(self, replies: dict[str, list[str | Exception]]): ...
    calls: list[tuple[str, list[dict[str, str]]]]   # 记录每次调用，供断言
    # complete：按节点名依次取出下一条；取到 Exception 就抛出；取完了抛 AssertionError
class OpenAICompatClient:
    def __init__(self, config: PipelineConfig, env: Mapping[str, str], *,
                 make_client: Callable[[str, str], Any] | None = None,
                 sleep: Callable[[float], None] = time.sleep): ...
def cost_of(response: LLMResponse, spec: ModelSpec) -> float   # 元
```
- `OpenAICompatClient.complete`：超时、连接失败、限流、服务端 5xx 时重试，最多 `max_network_retries` 次，第 i 次等待 `2 ** i` 秒；仍失败抛 `LLMError`（中文说明）。密钥缺失时抛 `ConfigError`，说明里写出要设置的环境变量名，**不得**打印密钥内容。
- `n2s.example.toml`：两档模型（`deepseek-flash` 2 / 8，`deepseek-v4-pro` 9 / 27，`base_url = "https://api.deepseek.com"`，`api_key_env = "DEEPSEEK_API_KEY"`）；n1、n3 用 pro，n2、n4、n5 用 flash。文件顶部注释写明价格的查询日期（2026-11-16）和“使用前请核对官方价格”。
- `.env.example`：只有一行 `DEEPSEEK_API_KEY=`。

**测试**：
- `test_example_config_loads`：示例配置能加载；n1 用的模型输入价 9、输出价 27。
- `test_config_rejects_unknown_node_or_missing_node`、`test_config_rejects_node_pointing_to_unknown_model`。
- `test_fake_llm_replays_in_order_and_records_calls`；`test_fake_llm_raises_scripted_exception`。
- `test_cost_of`：100 万输入 + 100 万输出，按 flash 计为 10.0 元。
- `test_client_retries_then_succeeds`：注入的假客户端前两次抛超时、第三次成功；`sleep` 被调用的参数为 `[1, 2]`。
- `test_client_gives_up_with_chinese_error`：一直失败时抛 `LLMError`，说明含中文。
- `test_missing_api_key_names_the_env_var_without_leaking`。

---

### Task 3：“反馈 → 重试 → 降级”循环

**文件**：新建 `pipeline/repair.py`、`src/novel2storyboard/prompts/__init__.py`（空）、`tests/pipeline/test_repair.py`。

**接口**（消费 Task 1、2；产出如下）：
```python
@dataclass
class CheckResult:
    issues: list[ValidationIssue] = field(default_factory=list)   # 触发重试
    warnings: list[str] = field(default_factory=list)             # 只给作者看
@dataclass
class NodeSpec(Generic[D, C]):
    name: str                                    # "n1" … "n5"，也是配置里的键
    draft_model: type[D]
    check: Callable[[D, C], CheckResult]
    parse: Callable[[str], tuple[D | None, list[ValidationIssue]]] | None = None  # 默认用 parse_json_as
@dataclass
class Attempt: reply: str; issues: list[ValidationIssue]; response: LLMResponse
@dataclass
class RepairOutcome(Generic[D]):
    draft: D | None            # 合格时有值
    warnings: list[str]
    last_issues: list[ValidationIssue]
    exhausted: bool            # True 表示重试用尽，调用方必须执行降级
    attempts: list[Attempt]
def load_prompt(node: str) -> tuple[int, str]    # (版本号, 正文)
def run_with_repair(spec, context, user_prompt: str, llm: LLMClient, config: PipelineConfig) -> RepairOutcome
```
- 消息顺序：`system`（Prompt 正文）、`user`（本次输入）。重试时追加 `assistant`（上一次的原始输出）和 `user`（“你上一次的输出有以下问题，请只修改有问题的地方，然后重新输出完整的 JSON：” + `format_issues(…, limit=max_feedback_issues)`）。
- `LLMError` 不在这里捕获，向上抛给运行器。

**测试**（用 `FakeLLM` 和一个只有一个字段的草稿模型）：
- `test_passes_first_time`：1 次调用，`exhausted` 为假。
- `test_retry_feeds_back_previous_output_and_issues`：第二次调用的消息里含上一次的原始输出和问题说明。
- `test_exhausted_after_max_retries`：3 次调用后 `exhausted` 为真、`draft` 为空、`last_issues` 非空、`attempts` 长度 3。
- `test_check_issues_trigger_retry_but_warnings_do_not`。
- `test_feedback_is_capped`：30 条问题时反馈文字含“另有 10 条”。
- `test_load_prompt_reads_version`。

---

### Task 4：运行目录

**文件**：新建 `pipeline/store.py`、`tests/pipeline/test_store.py`。

**接口**（产出）：
```python
def fingerprint(value: Any) -> str        # 对“键排序后的 JSON”取 sha256；支持 Pydantic 模型
class Status(StrEnum): PENDING; RUNNING; DONE; AWAITING_REVIEW; APPROVED; FAILED
class UnitState(StrictModel):
    status: Status = Status.PENDING
    input_fingerprint: str | None = None   # 生成时读入内容的指纹
    written_fingerprint: str | None = None # 程序写入时文件内容的指纹
    stale_reason: str | None = None        # 非空即“已过期”，与 status 相互独立
    degraded: bool = False
    warnings: list[str] = []
    failure: str | None = None
class RunStore:
    def __init__(self, root: Path): ...
    def write(self, key: str, artifact: BaseModel, *, input_fingerprint: str,
              status: Status = Status.DONE, degraded: bool = False, warnings: Sequence[str] = ()) -> None
    def read(self, key: str, model_cls: type[T]) -> T        # 文件损坏时抛 ArtifactError（中文，带解析问题）
    def read_text(self, key: str) -> str
    def exists(self, key: str) -> bool
    def state(self, key: str) -> UnitState
    def set_status(self, key: str, status: Status, *, failure: str | None = None) -> None
    def mark_stale(self, key: str, reason: str) -> None
    def clear_stale(self, key: str) -> None
    def is_modified(self, key: str) -> bool                  # 当前文件指纹 ≠ written_fingerprint
    def record_call(self, key: str, record: dict[str, Any]) -> None
    def total_cost(self) -> float                            # 汇总所有调用记录里的 cost
    def keys(self, prefix: str = "") -> list[str]
```
- 产物路径 `<root>/<key>.json`，状态 `<root>/state.json`，调用记录 `<root>/calls/<key>.<序号>.json`。
- 产物键：`source`、`n1/ch01`、`n2/bible_draft`、`n3/plan_draft`、`review1/bible`、`review1/plan`、`n4/E01`、`n5/E01`、`n5/E01.pristine`。
- 写文件用“先写临时文件再改名”，避免写到一半中断留下半个文件。

**测试**：
- `test_fingerprint_ignores_key_order_but_not_values`。
- `test_write_then_read_roundtrip_and_state`：写入后状态为已完成，两个指纹都有值。
- `test_is_modified_detects_hand_edit`：直接改文件内容后为真。
- `test_stale_flag_is_independent_of_status`：已确认的产物可以同时带过期原因；`clear_stale` 后原因为空、状态不变。
- `test_corrupt_artifact_raises_chinese_error`。
- `test_total_cost_sums_call_records`；`test_state_survives_reopen`（新建一个 `RunStore` 指向同一目录，状态仍在）。

---

### Task 5：N0 预处理

**文件**：新建 `pipeline/nodes/__init__.py`、`pipeline/nodes/n0_preprocess.py`、`tests/pipeline/nodes/test_n0.py`、`tests/fixtures/pipeline/novel_3ch.txt`（自写的 3 章短文，每章 6～10 段，含人物外貌描写和对白；内容必须原创）。

**接口**（产出）：
```python
class Paragraph(StrictModel): index: int; text: str
class Chapter(StrictModel): chapter: int; title: str; paragraphs: list[Paragraph]   # 至少 1 段
class Source(StrictModel):
    format_version: Literal["0.1"]; chapters: list[Chapter]
    def source_index(self) -> dict[int, int]
    def text_of(self, chapter: int, start: int, end: int) -> str      # 带段落号前缀的多行文本
    def char_count(self, chapter: int, start: int, end: int) -> int
def preprocess(text: str) -> Source        # 没有任何正文时抛 SourceError（中文）
def describe(source: Source) -> str        # 给命令行打印：共几章，每章标题、段数、字数
```
- 标题行的判断：去掉首尾空白（含全角空格）后长度不超过 30，且以“第 N 章 / 回 / 节 / 卷”（N 为阿拉伯数字或中文数字）或“序章、楔子、引子、尾声、番外”开头。
- 章节号按出现顺序从 1 分配。第一个标题之前如果有正文，单独成为一章，标题为“（开头）”。没有任何标题时，全文为一章，标题为“第 1 章”。

**测试**：
- `test_three_chapters_are_split_and_numbered`：示例文件得到 3 章，章节号 1、2、3，段落从 1 连续编号。
- `test_no_heading_means_one_chapter`；`test_text_before_first_heading_becomes_its_own_chapter`。
- `test_prologue_gets_a_normal_chapter_number`：“楔子”是第 1 章，“第一章”是第 2 章。
- `test_windows_newlines_fullwidth_indent_and_blank_lines`：`\r\n`、行首全角空格、连续空行都处理正确，段落文字不含首尾空白。
- `test_empty_file_raises_chinese_error`。
- `test_long_line_starting_with_chapter_word_is_not_a_heading`：“第一章的故事要从那年说起……”（超过 30 字）算正文。
- `test_source_index_and_text_of`。

---

### Task 6：N1 章节理解

**文件**：新建 `pipeline/nodes/n1_understand.py`、`prompts/n1.md`、`tests/pipeline/nodes/test_n1.py`、`tests/fixtures/pipeline/n1_ch01_reply.json`（一份合格的示例输出）。

**接口**（产出；规则见设计文档 6.2）：
```python
class Importance(StrEnum): CORE = "core"; SUPPORTING = "supporting"; COLOR = "color"
class PlotPointDraft(StrictModel):
    summary: str  # 1～40 字
    paragraphs: tuple[int, int]; importance: Importance; characters: list[str]; location: str
class CharacterMention(StrictModel): name: str; aliases: list[str] = []; appearance_quotes: list[str] = []; notes: str | None = None
class LocationMention(StrictModel): name: str; description_quotes: list[str] = []
class UnderstandingDraft(StrictModel):
    summary: str  # 1～200 字
    plot_points: list[PlotPointDraft]  # 至少 1 个
    character_mentions: list[CharacterMention]; location_mentions: list[LocationMention]
class PlotPoint(PlotPointDraft): plot_point_id: str; chapter: int
class ChapterUnderstanding(StrictModel):
    format_version: Literal["0.1"]; chapter: int; summary: str; plot_points: list[PlotPoint]
    character_mentions: list[CharacterMention]; location_mentions: list[LocationMention]
    degraded: bool = False; issues: list[str] = []
def check_understanding(draft: UnderstandingDraft | ChapterUnderstanding, chapter: Chapter) -> CheckResult   # 审核点 1 会用它重查作者改过的结果
def assemble_understanding(draft: UnderstandingDraft, chapter: Chapter) -> ChapterUnderstanding
def fallback_understanding(chapter: Chapter, reasons: list[str]) -> ChapterUnderstanding
def n1_input(chapter: Chapter, known_names: list[str]) -> dict      # 节点实际读入的内容，用于指纹和 Prompt
def run_n1(chapter, known_names, llm, config) -> tuple[ChapterUnderstanding, RepairOutcome]
```
- 情节点编号 `P{章节号:02d}-{序号:02d}`。
- 提示：连续 10 段以上没有被任何情节点覆盖。
- Prompt 必须写明：输出的 JSON 结构（逐个字段）、程序会检查的硬性规则、外貌和环境描写要**照抄原文**。

**测试**：
- `test_valid_reply_passes_and_gets_ids`：编号为 `P01-01`、`P01-02`……。
- `test_paragraph_out_of_range_is_an_issue`；`test_plot_points_must_follow_source_order`。
- `test_character_or_location_not_in_mentions_is_an_issue`。
- `test_uncovered_stretch_is_a_warning_not_an_issue`。
- `test_draft_with_plot_point_id_is_rejected`：草稿里出现 `plot_point_id` 字段时解析报 `unknown_field`。
- `test_fallback_is_one_core_point_covering_the_chapter`：`degraded` 为真，摘要是 `PLACEHOLDER`，段落范围覆盖整章。
- `test_run_n1_retries_then_falls_back`：`FakeLLM` 连续 3 次返回不合格内容，结果是保底、调用了 3 次。
- `test_prompt_mentions_every_draft_field`：Prompt 正文包含草稿模型（含嵌套模型）的每个字段名。

---

### Task 7：N2 设定库合并

**文件**：新建 `pipeline/nodes/n2_bible.py`、`prompts/n2.md`、`tests/pipeline/nodes/test_n2.py`、`tests/fixtures/pipeline/n2_reply.json`。

**接口**（产出；规则见设计文档 6.3）：
```python
class Basis(StrEnum): FROM_TEXT = "from_text"; INFERRED = "inferred"
class CharacterDraft(StrictModel):
    name: str; aliases: list[str] = []; role: CharacterRole
    appearance: str; appearance_basis: Basis; default_outfit: str; outfit_basis: Basis; personality: str | None = None
class LocationDraft(StrictModel): name: str; aliases: list[str] = []; description: str; description_basis: Basis
class IgnoredName(StrictModel): name: str; reason: str
class MergedNames(StrictModel): names: list[str]; reason: str
class BibleReply(StrictModel):          # 模型输出的草稿
    characters: list[CharacterDraft]; locations: list[LocationDraft]   # locations 至少 1 个
    ignored_names: list[IgnoredName] = []; merged_names: list[MergedNames] = []
class CharacterCard(CharacterDraft): character_id: str
class LocationCard(LocationDraft): location_id: str
class BibleDraft(StrictModel):          # 存盘、供作者在审核点 1 编辑
    format_version: Literal["0.1"]; characters: list[CharacterCard]; locations: list[LocationCard]
    ignored_names: list[IgnoredName] = []; merged_names: list[MergedNames] = []
    degraded: bool = False; issues: list[str] = []
def check_bible(reply: BibleReply | BibleDraft, understandings: list[ChapterUnderstanding]) -> CheckResult
def assemble_bible(reply: BibleReply) -> BibleDraft
def fallback_bible(understandings, reasons) -> BibleDraft
def to_story_bible(draft: BibleDraft, settings: ProjectSettings) -> StoryBible   # 去掉 basis、场景别名等草稿专用字段
def resolve_character(draft: BibleDraft, name: str) -> str | None                # 姓名或别名 → 角色编号
def resolve_location(draft: BibleDraft, name: str) -> str | None
```
- “服饰是否推断”设计文档没有单列，这里加 `outfit_basis`，理由与外貌相同。

**测试**：
- `test_valid_reply_passes_and_gets_ids`（`C01…`、`L01…`）。
- `test_mention_matched_by_alias_counts_as_assigned`；`test_ignored_name_counts_as_assigned`。
- `test_unassigned_mention_is_an_issue`；`test_duplicate_character_name_is_an_issue`；`test_needs_at_least_one_location`。
- `test_fallback_covers_every_mentioned_name_and_location`；`test_fallback_adds_placeholder_location_when_none_mentioned`。
- `test_to_story_bible_is_valid_and_drops_draft_only_fields`：结果能通过 `StoryBible` 校验，带 `schema_version`。
- `test_prompt_mentions_every_draft_field`。

---

### Task 8：N3 剧情压缩与分集

**文件**：新建 `pipeline/nodes/n3_plan.py`、`prompts/n3.md`、`tests/pipeline/nodes/test_n3.py`、`tests/fixtures/pipeline/n3_reply.json`。

**接口**（产出；规则见设计文档 6.4）：
```python
class DecisionKind(StrEnum): KEEP = "keep"; MERGE = "merge"; DROP = "drop"
class Decision(StrictModel): plot_point_id: str; decision: DecisionKind; merged_into: str | None = None; reason: str | None = None
class EpisodeOutlineDraft(StrictModel):
    title: str; synopsis: str  # 1～100 字
    plot_point_ids: list[str]  # 至少 1 个
    hook: str
class PlanReply(StrictModel): decisions: list[Decision]; episodes: list[EpisodeOutlineDraft]  # 至少 1 集
class EpisodeOutline(EpisodeOutlineDraft): episode_id: str
class EpisodePlan(StrictModel):
    format_version: Literal["0.1"]; decisions: list[Decision]; episodes: list[EpisodeOutline]
    degraded: bool = False; issues: list[str] = []
    def points_of(self, episode_id: str) -> list[str]   # 本集保留的情节点 + 合并进它们的情节点
def check_plan(plan: PlanReply | EpisodePlan, plot_points: list[PlotPoint], source: Source, targets: EpisodeTargets) -> CheckResult
def assemble_plan(reply: PlanReply, confirmed_ids: Sequence[str] = ()) -> EpisodePlan
def fallback_plan(understandings: list[ChapterUnderstanding], reasons) -> EpisodePlan
```
- `assemble_plan`：首次分配 `E01…`。传入 `confirmed_ids` 时用于审核后重新确认：已有编号的集保持不变，新增的集取“最大编号加 1”。

**测试**：
- `test_valid_reply_passes`。
- 每条硬性规则一个测试：漏掉某个情节点的决定；同一个情节点有两个决定；保留的情节点没有归属或属于两集；合并目标不存在或不是保留的；`merge`、`drop` 没写理由；集内或集间不按原文顺序；某集引用了被删除的情节点。
- `test_dropping_a_core_point_is_a_warning`；`test_episode_source_chars_far_off_target_is_a_warning`（少于 500 或多于 3000 字）。
- `test_fallback_keeps_everything_one_episode_per_chapter`。
- `test_points_of_includes_merged_points`。
- `test_assemble_keeps_confirmed_ids_and_appends_new`。
- `test_prompt_mentions_every_draft_field`。

---

### Task 9：N4 剧本化

**文件**：新建 `pipeline/nodes/n4_script.py`、`prompts/n4.md`、`tests/pipeline/nodes/test_n4.py`、`tests/fixtures/pipeline/n4_E01_reply.json`。

**接口**（产出；规则见设计文档 6.5）：
```python
class LineType(StrEnum): ACTION = "action"; DIALOGUE = "dialogue"; INNER = "inner"; NARRATION = "narration"; OFF_SCREEN = "off_screen"
class ScriptLineDraft(StrictModel): type: LineType; speaker_id: str | None = None; text: str; emotion: str | None = None; plot_point_id: str
class ScriptSceneDraft(StrictModel):
    location_id: str; time_of_day: TimeOfDay; weather_lighting: str | None = None; summary: str
    lines: list[ScriptLineDraft]  # 至少 1 行
class ScriptReply(StrictModel): scenes: list[ScriptSceneDraft]  # 至少 1 场
class ScriptLine(ScriptLineDraft): line_id: str
class ScriptScene(StrictModel): scene_id: str; ...; lines: list[ScriptLine]
class Script(StrictModel):
    format_version: Literal["0.1"]; episode_id: str; scenes: list[ScriptScene]; degraded: bool = False; issues: list[str] = []
    def line(self, line_id: str) -> ScriptLine
    def spoken_lines(self) -> list[ScriptLine]      # 除 action 以外的行
@dataclass
class N4Context:
    outline: EpisodeOutline; previous: EpisodeOutline | None   # 上一集的大纲，用于衔接；第一集为 None
    plan: EpisodePlan; bible: StoryBible; max_line_chars: int; targets: EpisodeTargets
def max_line_chars(config: PipelineConfig, bible: StoryBible) -> int   # min(30, 时长上限 × 4)
def check_script(reply: ScriptReply | Script, ctx: N4Context) -> CheckResult
def assemble_script(reply: ScriptReply, episode_id: str) -> Script
def fallback_script(ctx: N4Context, plot_points: dict[str, PlotPoint], reasons) -> Script
```
- 编号：场次 `E01-S01…`，剧本行 `E01-L001…`（一集之内连续）。
- 说话人规则与分镜格式一致：旁白不填 `speaker_id`，其他台词必填，动作行不填。

**测试**：
- `test_valid_reply_passes_and_gets_ids`。
- 每条硬性规则一个测试：引用不存在的场景、角色、情节点；引用了不属于本集的情节点；**可以引用被合并进本集的情节点**；保留的情节点没有被任何一行引用；台词只有标点；台词超过上限；动作行填了说话人；对白没填说话人。
- `test_line_limit_follows_shot_duration_cap`：时长上限设为 5 秒时，21 字的台词不合格。
- `test_dialogue_total_off_target_is_a_warning`。
- `test_fallback_has_one_action_line_per_kept_point`。
- `test_prompt_mentions_every_draft_field`。

---

### Task 10：N5 分镜拆解、N6 组装与降级、保存分镜

**文件**：新建 `pipeline/nodes/n5_storyboard.py`、`pipeline/nodes/n6_assemble.py`、`pipeline/episode_io.py`、`prompts/n5.md`、`tests/pipeline/nodes/test_n5.py`、`tests/pipeline/nodes/test_n6.py`、`tests/pipeline/test_episode_io.py`、`tests/fixtures/pipeline/n5_E01_reply.json`。

**接口**（产出；规则见设计文档 6.6、6.7、6.8）：
```python
# n5_storyboard.py
class ShotDraft(StrictModel):
    line_ids: list[str]  # 至少 1 个
    beat: Beat; summary: ShotSummary; shot_size: ShotSize; camera_angle: CameraAngle
    camera_movement: CameraMovement; keyframe: NonEmptyStr; action: NonEmptyStr
    duration_sec: float; characters: list[ShotCharacter]
class SceneShotsDraft(StrictModel): scene_id: str; shots: list[ShotDraft]   # 至少 1 个
class StoryboardReply(StrictModel): scenes: list[SceneShotsDraft]
def parse_storyboard_reply(text: str) -> tuple[StoryboardReply | None, list[ValidationIssue]]
    # 先整体解析；失败时逐个镜头解析，返回的问题位置精确到“第几场第几个镜头”
def parse_shots_leniently(text: str) -> tuple[list[tuple[str, int, ShotDraft | None]], bool]
    # 供降级使用：返回 (场次编号, 镜头下标, 草稿或 None) 列表，以及“结构是否可用”
def check_coverage(reply: StoryboardReply, script: Script) -> list[ValidationIssue]   # 草稿层
# n6_assemble.py
@dataclass
class N5Context: script: Script; outline: EpisodeOutline; plot_points: dict[str, PlotPoint]; bible: StoryBible; source_index: dict[int, int]
def assemble_episode(reply: StoryboardReply, ctx: N5Context) -> EpisodeDocument
def check_storyboard(reply: StoryboardReply, ctx: N5Context) -> CheckResult     # 草稿层 + 格式层 + 跨对象层
def fallback_shot(lines: list[ScriptLine], shot_id: str, order: int, ctx: N5Context, reasons: list[str]) -> Shot
def fallback_episode(ctx: N5Context, reasons: list[str]) -> EpisodeDocument    # 整集降级：每个剧本行一个保底镜头
def degrade(last_reply_text: str, last_issues: list[ValidationIssue], ctx: N5Context) -> EpisodeDocument
def run_n5(ctx: N5Context, llm, config) -> tuple[EpisodeDocument, RepairOutcome]
# episode_io.py
def save_episode(store: RunStore, key: str, doc: EpisodeDocument, bible: StoryBible,
                 source_index: dict[int, int], *, input_fingerprint: str, status: Status) -> list[ValidationIssue]
    # 返回非空列表表示被拒绝、没有写文件
def load_episode(store: RunStore, key: str) -> EpisodeDocument
```
- 草稿层规则：每个台词类剧本行恰好被一个镜头引用；每个动作行至少被一个镜头引用；镜头只能引用本场次的行；同一个镜头引用的行在剧本里连续。
- `source_ref`：取 `line_ids` 第一行所属情节点的章节；段落范围取这些行里属于该章节的情节点的最小起始段到最大结束段。
- `check_storyboard` 要把跨对象层报出的问题位置（镜头编号）换回草稿里的位置（第几场第几个镜头），模型才看得懂。
- `degrade` 的判断顺序：解析不出可用结构 → 整集降级；引用关系有任何问题 → 整集降级；否则只替换不合格的镜头。
- `fallback_shot`：出镜角色为所引用台词里“对白”的说话人（表情、姿态填 `PLACEHOLDER`）；台词和出处保留；问题列表写入原因。
- `save_episode`：格式层不过 → 拒绝；跨对象层的问题落在普通镜头上 → 拒绝；落在 `needs_human` 镜头上 → 追加进该镜头的 `issues`（不重复追加）后保存。
- N4 已降级的集不调用 N5：由运行器直接调用 `fallback_episode`，原因写“剧本生成失败，请先修改剧本，再重跑分镜”。

**测试**：
- `test_valid_reply_assembles_into_valid_episode`：组装结果通过 `validate_episode`；台词文字与剧本逐字相同；`status` 全为 `draft`；`edited_by_human` 全为假；编号形如 `E01-S01-K01`。
- `test_source_ref_is_derived_from_plot_points`；`test_source_chapters_title_synopsis_come_from_plan`。
- **反目标**：`test_reply_with_status_or_shot_id_is_rejected`（`unknown_field`）；`test_reply_with_dialogue_text_is_rejected`。
- 草稿层每条规则一个测试：漏引用台词、重复引用台词、引用别的场次的行、引用不存在的行、引用的行不连续、动作行没人引用。
- `test_cross_object_issue_points_back_to_draft_position`：出镜角色不存在时，问题位置形如“第 1 场第 2 个镜头”。
- `test_one_bad_shot_does_not_spoil_parsing_of_others`。
- 降级：`test_coverage_problem_degrades_whole_episode`（两个镜头引用同一句台词 → 结果里这句台词只出现一次）；`test_unparseable_reply_degrades_whole_episode`；`test_bad_fields_degrade_only_that_shot`（其余镜头原样保留）。
- `test_fallback_shot_puts_speakers_on_screen`：保底镜头不会触发“说话人不在画面里”。
- `save_episode`：`test_rejects_format_errors`；`test_rejects_cross_issue_on_normal_shot`；`test_accepts_cross_issue_on_needs_human_shot_and_records_it`（60 字台词的保底镜头存得下去，`issues` 里有“时长超限”，重复保存不会重复追加）；`test_saved_file_reads_back_equal`。
- `test_prompt_mentions_every_draft_field`。

---

### Task 11：审核点

**文件**：新建 `pipeline/review.py`、`tests/pipeline/test_review.py`。

**接口**（产出；规则见设计文档 6.8、7.4）：
```python
def find_placeholders(value: Any, path: str = "") -> list[str]     # 返回含 PLACEHOLDER 的字段路径
def mark_human_edits(current: EpisodeDocument, pristine: EpisodeDocument) -> EpisodeDocument
    # 按 shot_id 比较；内容不同或原始输出里没有的镜头，edited_by_human 置真
@dataclass
class ReviewResult: ok: bool; issues: list[ValidationIssue]; warnings: list[str]
def confirm_review1(store: RunStore, source: Source, config: PipelineConfig, settings: ProjectSettings) -> ReviewResult
def confirm_review2(store: RunStore, episode_id: str, source: Source) -> ReviewResult
def keep_as_valid(store: RunStore, key: str, source: Source) -> ReviewResult    # “确认仍然有效”
def review1_is_current(store: RunStore) -> bool   # 已确认，且草稿自确认以来没有被改动
```
- `confirm_review1`：读取各章理解、设定库草稿、分集计划草稿（作者可能改过）→ 重新执行 6.2、6.3、6.4 的检查 → 扫描占位文字 → 全部通过后写入 `review1/bible`（正式设定库）和 `review1/plan`，并记录三类草稿此刻的指纹。文件损坏时把解析问题作为 `issues` 返回，不抛异常。
- `confirm_review2`：读取当前分镜 → 对照原始输出标记人工改动 → 格式层和跨对象层检查 → 不得有 `needs_human` 镜头、不得有占位文字 → 通过后全部镜头置为 `approved`，经 `save_episode` 保存，状态为已确认。提示：与剧本逐句比对台词，不一致的列出。
- `keep_as_valid`：对过期产物重做校验，通过后清除过期标记，内容不变。

**测试**：
- `test_confirm_review1_writes_official_files`；`test_confirm_review1_rejects_placeholders_and_lists_paths`。
- `test_confirm_review1_rechecks_edited_plan`：作者把计划改成“某情节点属于两集”后被拒绝。
- `test_author_can_ignore_a_character_by_listing_the_name`。
- `test_corrupt_draft_file_is_reported_not_raised`（审查重点第 5 条）。
- `test_editing_draft_after_confirm_reopens_review`：`review1_is_current` 变为假。
- `test_mark_human_edits`：改过 `keyframe` 的镜头为真，没改的为假。
- `test_confirm_review2_rejects_needs_human_and_placeholders`；`test_confirm_review2_approves_all_shots`。
- `test_confirm_review2_warns_when_dialogue_differs_from_script`（只提示，不拒绝）。
- `test_keep_as_valid_clears_stale_and_keeps_content`。

---

### Task 12：编排、命令行与全流程测试

**文件**：新建 `pipeline/runner.py`、`pipeline/cli.py`、`tests/pipeline/test_runner.py`、`tests/pipeline/test_cli.py`、`scripts/smoke_real_llm.py`；修改 `pyproject.toml`（`[project.scripts] n2s = "novel2storyboard.pipeline.cli:main"`）、`AGENTS.md`、`docs/devlog.md`。

**接口**（产出；规则见设计文档 7.4～7.6）：
```python
@dataclass
class CostEstimate: calls: int; max_calls: int; max_cost: float; detail: str    # detail 为给作者看的中文明细
def estimate_cost(source: Source, store: RunStore, config: PipelineConfig) -> CostEstimate
    # 按“1 字 ≈ 1 token”、各节点的调用次数和重试上限估算最坏情况；只计算还没完成的部分
class BudgetExceeded(Exception): ...
@dataclass
class RunReport: stopped_at: str; reason: str; ran: list[str]; skipped: list[str]
def refresh_staleness(store: RunStore, source: Source, config: PipelineConfig) -> list[str]
    # 对每个已有产物，用当前上游重新计算“它实际读入内容的指纹”，与记录不同就标为过期；返回新标记的键
def run(store: RunStore, llm: LLMClient, config: PipelineConfig, *,
        settings: ProjectSettings, approve_cost: Callable[[CostEstimate], bool]) -> RunReport
def rerun(store, key: str, llm, config, *, settings, force: bool = False) -> RunReport
    # 目标产物里有人工改动且 force 为假时，不执行，在报告里列出会被覆盖的内容
```
- `refresh_staleness` 还要处理“分集计划里已经没有的剧集”：它们的剧本和分镜文件保留在盘上，标为过期，原因写“这一集已从分集计划中删除”。
- `run` 的行为：先 `refresh_staleness`；跳过状态为已完成或已确认且未过期的单元；第一段跑完后状态置为“等待审核”并停下；`review1_is_current` 为真时才跑第二段；每集跑完后置为“等待审核”。
- 每次模型调用后写调用记录（节点、Prompt 版本、消息、原始输出、问题、第几次、模型名、token、耗时、费用），并检查 `store.total_cost()`，超过上限抛 `BudgetExceeded`。
- 捕获 `LLMError` 和 `BudgetExceeded`：当前单元状态置为失败并写明原因，`run` 正常返回报告，不抛出。
- 命令行（`argparse`）：`n2s new <原文文件> --run <目录>`、`n2s run`、`n2s status`、`n2s approve review1 | <剧集编号>`、`n2s rerun <键> [--force]`、`n2s keep <键>`；通用参数 `--run <目录>`、`--config <文件>`。`n2s run` 打印费用估算，等待输入 `y` 才继续（`--yes` 跳过）。密钥用 `python-dotenv` 从 `.env` 读取。
- `scripts/smoke_real_llm.py`：用真实模型跑示例小说的 N1（只跑一章），打印用量和费用。文件顶部注明“会产生费用，运行前需用户同意”。**本任务不运行它。**

**测试**（全部使用 `FakeLLM` 和各任务的示例输出）：
- `test_full_run_stops_at_review1_then_finishes_after_confirm`：第一次 `run` 停在审核点 1；确认后再 `run`，每集都停在审核点 2；每集的分镜文件通过 `validate_episode`。
- `test_second_run_makes_no_llm_calls`：全部完成后再 `run`，`FakeLLM.calls` 不增加。
- `test_network_failure_marks_failed_and_resumes`（审查重点第 3 条）：N3 抛 `LLMError` → 报告停在 n3、状态为失败；换一个假模型再 `run`，N1、N2 不再调用。
- `test_budget_exceeded_stops_and_keeps_artifacts`（审查重点第 4 条）。
- `test_cost_not_approved_means_no_calls`。
- `test_stage2_refuses_when_review1_was_edited`。
- `test_editing_one_episode_title_only_stales_that_episode`；`test_editing_appearance_does_not_stale_scripts`。
- `test_degraded_script_skips_n5_and_blocks_review2`。
- `test_rerun_refuses_to_overwrite_human_edits_without_force`。
- `test_estimate_cost_counts_only_unfinished_units`。
- 命令行：`test_cli_new_prints_chapter_summary`；`test_cli_status_lists_stale_degraded_and_warnings`；`test_cli_approve_prints_issues_and_returns_nonzero`。

**收尾**：更新 `AGENTS.md` 的目录结构和常用命令；更新 `docs/devlog.md`；用 `requesting-code-review` 技能做一次整体审查，结论如实汇报给用户。
