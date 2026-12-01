# 分镜格式（Schema）实现计划

> **状态：已全部完成（2026-11-16）。** 执行结果和偏离计划的决定见 `docs/devlog.md` 日志 #8。下面的复选框没有逐个勾选，以开发日志为准。

> **给执行者（AI 或人）**：按任务顺序逐个执行。每个步骤用复选框 `- [ ]` 跟踪进度。每完成一个任务，更新 `docs/devlog.md`，然后停下来向用户汇报（遵守 `AGENTS.md` 的硬性规则）。

**目标**：用代码定义已审批的分镜格式，以及所有“程序能判断”的校验规则，并实现降级用的保底镜头。

**架构**：用 Pydantic 定义数据模型。单个对象内部能判断的规则（必填、选项合法、长度、台词说话人）放在模型里；需要跨对象比对的规则（引用是否存在、原文范围、时长上限）放在独立的校验函数里。所有校验失败都转换成**中文**的问题列表，以后可以原样反馈给大模型，让它修复。

**技术栈**：Python 3.12、uv、Pydantic v2、pytest、ruff（见 ADR-008）。

**设计依据**：[docs/specs/2026-11-16-storyboard-schema-design.md](../specs/2026-11-16-storyboard-schema-design.md)。执行前必须先读设计文档。

**不在本计划范围内**：调用大模型、“修复 → 重试”的循环（属于节点层，下一个计划再做）、给原文段落编号的预处理（这里只接收“章节号 → 段落数”的映射）、审核界面。

## 全局约束

- Python 版本固定为 3.12（写在 `.python-version` 中）。
- `schema_version` 固定为字符串 `"0.1"`。
- 所有固定选项的英文代码，必须与设计文档第 4 节**逐字一致**。
- 所有模型都拒绝未定义的字段（`extra="forbid"`），防止大模型自己编造字段。
- 单镜头时长上限默认 8 秒；台词时长按每秒 4 个字估算，只计汉字、字母和数字（`str.isalnum()` 为真的字符）。
- 降级保底值：`medium`、`eye_level`、`static`、`setup`；占位文字为 `【待人工补充】`；没有台词时时长为 3 秒。
- 所有面向用户或模型的错误信息都用中文。
- 单个源代码文件不超过 300 行。
- git 提交只在用户同意后执行。

## 审查重点

以下 5 类输入是设计文档没有明说、但最可能出问题的情况，每一类都在对应任务里有测试：

1. **模型用中文填选项**，比如 `shot_size` 填了“特写”：应判为不合格，错误信息列出所有合法值，不能悄悄接受（任务 2、任务 5）。
2. **台词为空，或者只有标点和空格**：应判为不合格（任务 3）。
3. **时长为 0、负数或小数**：0 和负数不合格；小数（如 5.5）合法（任务 3）。
4. **同一个镜头里重复出现同一个角色**：应判为不合格（任务 3）。
5. **编号重复、顺序重复，或镜头编号与所属场次不符**：应在跨对象校验中报告（任务 6）。

---

## 文件结构

```
novel2storyboard/
├── pyproject.toml                    # 项目配置与依赖（uv 生成）
├── uv.lock                           # 锁定的依赖版本（uv 生成）
├── .python-version                   # 3.12
├── src/novel2storyboard/
│   ├── __init__.py
│   └── schema/
│       ├── __init__.py               # 对外导出
│       ├── enums.py                  # 所有固定选项 + 中文标签
│       ├── bible.py                  # 项目设置、角色卡、场景卡
│       ├── episode.py                # 剧集、场次、镜头、台词
│       ├── duration.py               # 台词字数与时长估算
│       ├── ids.py                    # 编号生成
│       ├── parse.py                  # JSON 解析 + 中文错误信息
│       ├── validate.py               # 跨对象校验
│       └── fallback.py               # 降级保底镜头
└── tests/
    ├── test_smoke.py
    ├── fixtures/
    │   ├── example_bible.json
    │   └── example_episode.json
    └── schema/
        ├── test_enums.py
        ├── test_bible.py
        ├── test_episode.py
        ├── test_duration_ids.py
        ├── test_parse.py
        ├── test_validate.py
        └── test_fallback.py
```

---

### 任务 1：搭建开发环境

**文件**：
- 新建：`pyproject.toml`、`uv.lock`、`.python-version`、`src/novel2storyboard/__init__.py`（均由 uv 生成）
- 新建：`tests/test_smoke.py`
- 修改：`AGENTS.md`（第 5 节目录结构，新增“常用命令”）

- [ ] **步骤 1：安装 uv**（用户已同意，需要联网）

运行：`curl -LsSf https://astral.sh/uv/install.sh | sh`
预期：`~/.local/bin/uv --version` 输出版本号。

- [ ] **步骤 2：初始化项目**

运行：`uv init --lib --python 3.12 --name novel2storyboard`，在项目根目录执行。
预期：生成 `pyproject.toml`、`.python-version`（内容为 `3.12`）和 `src/novel2storyboard/__init__.py`。如果 uv 额外生成了 `README.md`，**删除它**，README 以后单独写。

- [ ] **步骤 3：安装依赖**

运行：`uv add pydantic`，然后运行 `uv add --dev pytest ruff`
预期：`pyproject.toml` 中出现这三个依赖，并生成 `uv.lock`。

- [ ] **步骤 4：写入工具配置**

在 `pyproject.toml` 中加入 `[tool.pytest.ini_options] testpaths = ["tests"]`，以及 `[tool.ruff] line-length = 100`。

- [ ] **步骤 5：写冒烟测试**

```python
# tests/test_smoke.py
def test_package_importable():
    import novel2storyboard  # noqa: F401
```

- [ ] **步骤 6：运行测试**

运行：`uv run pytest`
预期：`1 passed`。

- [ ] **步骤 7：更新文档**

在 `AGENTS.md` 中更新目录结构，并新增“常用命令”：`uv run pytest`（运行测试）、`uv run ruff check .`（代码检查）、`uv run ruff format .`（格式化）。更新 devlog。

---

### 任务 2：固定选项与中文标签

**文件**：新建 `src/novel2storyboard/schema/enums.py`、`tests/schema/test_enums.py`

**接口**：
- 产出：9 个 `StrEnum` 类，即 `ShotSize`、`CameraAngle`、`CameraMovement`、`Beat`、`TimeOfDay`、`DialogueType`、`ShotStatus`、`CharacterRole`、`AspectRatio`；以及函数 `zh_label(value: StrEnum) -> str`。

取值必须与设计文档完全一致：
- `ShotSize`：extreme_long、long、medium、close、close_up
- `CameraAngle`：eye_level、high、low、over_shoulder、pov
- `CameraMovement`：static、push_in、pull_out、pan、track、follow、crane
- `Beat`：setup、buildup、conflict、twist、emotion、transition
- `TimeOfDay`：dawn、day、dusk、night
- `DialogueType`：dialogue、inner、narration、off_screen
- `ShotStatus`：draft、approved、needs_human
- `CharacterRole`：protagonist、supporting、minor
- `AspectRatio`：`9:16`、`16:9`

中文标签照抄设计文档，比如 close_up → “特写”，push_in → “推”，`9:16` → “竖屏”。

- [ ] **步骤 1：写失败测试**

```python
from novel2storyboard.schema.enums import (
    ShotSize, CameraMovement, DialogueType, AspectRatio, zh_label,
    CameraAngle, Beat, TimeOfDay, ShotStatus, CharacterRole,
)

ALL_ENUMS = [ShotSize, CameraAngle, CameraMovement, Beat, TimeOfDay,
             DialogueType, ShotStatus, CharacterRole, AspectRatio]

def test_codes_match_spec():
    assert [e.value for e in ShotSize] == ["extreme_long", "long", "medium", "close", "close_up"]
    assert [e.value for e in CameraMovement] == [
        "static", "push_in", "pull_out", "pan", "track", "follow", "crane"]
    assert [e.value for e in AspectRatio] == ["9:16", "16:9"]

def test_every_member_has_zh_label():
    for enum_cls in ALL_ENUMS:
        for member in enum_cls:
            assert zh_label(member)  # 不为空

def test_zh_label_values():
    assert zh_label(ShotSize.CLOSE_UP) == "特写"
    assert zh_label(DialogueType.OFF_SCREEN) == "画外音"

def test_chinese_value_is_not_a_valid_code():
    import pytest
    with pytest.raises(ValueError):
        ShotSize("特写")
```

- [ ] **步骤 2：运行测试，确认失败**：`uv run pytest tests/schema/test_enums.py -v`，预期因模块不存在而报错。
- [ ] **步骤 3：实现 `enums.py`**：中文标签用一个 `dict[StrEnum, str]` 保存，`zh_label` 查这个表。
- [ ] **步骤 4：运行测试，确认通过。**
- [ ] **步骤 5：更新 devlog，向用户汇报。**

---

### 任务 3：数据模型（卡片 + 剧集 / 场次 / 镜头）

**文件**：新建 `schema/bible.py`、`schema/episode.py`、`tests/schema/test_bible.py`、`tests/schema/test_episode.py`、`tests/fixtures/example_bible.json`、`tests/fixtures/example_episode.json`

**接口**：
- 消费：任务 2 的所有枚举。
- 产出（`bible.py`）：`ProjectSettings(aspect_ratio=AspectRatio.PORTRAIT, max_shot_duration_sec: float = 8)`、`Outfit(outfit_id, description)`、`Character`、`Location`、`StoryBible(settings, characters, locations)`。
- 产出（`episode.py`）：`SourceRef(chapter: int, paragraphs: tuple[int, int])`、`ShotCharacter`、`Dialogue`、`Shot`、`Scene`、`Episode`、`EpisodeDocument(schema_version: Literal["0.1"], episode: Episode)`。
- 字段名和必填规则逐字照抄设计文档 4.0～4.7。
- 所有模型使用 `ConfigDict(extra="forbid")`。

**模型内部规则**：
- 必填的文本字段去掉首尾空格后不能为空。用一个公共类型 `NonEmptyStr`（`Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]`）。
- `Shot.summary` 不超过 30 个字，`Episode.synopsis` 不超过 100 个字。
- `Shot.duration_sec ≥ 1`，允许小数；`ProjectSettings.max_shot_duration_sec > 0`。（更正：原先写的是 `> 0`，与设计文档 4.5 的“范围 1 至上限”不符，独立审查发现后已改。）
- `SourceRef.paragraphs` 的起始段号 ≥ 1，且起始段号 ≤ 结束段号。
- `Scene.shots` 至少 1 个；`Episode.scenes` 至少 1 个。
- `Dialogue`：`narration` 类型的 `speaker_id` 必须为空，其他类型必须有值；`text` 中至少包含 1 个 `str.isalnum()` 为真的字符。
- `Shot.characters` 中的 `character_id` 不能重复。

- [ ] **步骤 1：创建测试数据**：`example_episode.json` 照抄设计文档第 10 节的示例。`example_bible.json` 包含：设置（`9:16`，8 秒）；角色 C01 林晚（主角）、C02 顾川（主角），外貌和默认服饰各写一句；场景 L01“顾家老宅·书房”。

- [ ] **步骤 2：写失败测试**（`test_episode.py` 的核心断言如下，`test_bible.py` 按同样思路覆盖角色卡必填字段和设置的默认值）

```python
import json, pytest
from pydantic import ValidationError
from novel2storyboard.schema.episode import EpisodeDocument, Dialogue

def load_example() -> dict:
    with open("tests/fixtures/example_episode.json", encoding="utf-8") as f:
        return json.load(f)

def first_shot(d): return d["episode"]["scenes"][0]["shots"][0]

def test_spec_example_is_valid():
    doc = EpisodeDocument.model_validate(load_example())
    assert doc.episode.scenes[0].shots[0].shot_id == "E01-S03-K05"

def test_unknown_field_rejected():
    d = load_example(); first_shot(d)["prompt"] = "xxx"
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

def test_chinese_enum_value_rejected():
    d = load_example(); first_shot(d)["shot_size"] = "特写"
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

@pytest.mark.parametrize("value,ok", [(0, False), (-1, False), (5.5, True)])
def test_duration_bounds(value, ok):
    d = load_example(); first_shot(d)["duration_sec"] = value
    if ok: EpisodeDocument.model_validate(d)
    else:
        with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

def test_summary_over_30_chars_rejected():
    d = load_example(); first_shot(d)["summary"] = "字" * 31
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

def test_duplicate_character_in_shot_rejected():
    d = load_example(); chars = first_shot(d)["characters"]; chars.append(dict(chars[0]))
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

@pytest.mark.parametrize("text", ["", "   ", "……！？"])
def test_dialogue_without_speech_chars_rejected(text):
    with pytest.raises(ValidationError):
        Dialogue(type="dialogue", speaker_id="C01", text=text)

def test_narration_must_have_no_speaker():
    with pytest.raises(ValidationError):
        Dialogue(type="narration", speaker_id="C01", text="那年冬天很冷")
    Dialogue(type="narration", speaker_id=None, text="那年冬天很冷")

def test_non_narration_requires_speaker():
    with pytest.raises(ValidationError):
        Dialogue(type="dialogue", speaker_id=None, text="你好")

def test_source_ref_range_must_be_ordered():
    d = load_example(); first_shot(d)["source_ref"]["paragraphs"] = [16, 14]
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)

def test_schema_version_must_be_0_1():
    d = load_example(); d["schema_version"] = "0.2"
    with pytest.raises(ValidationError): EpisodeDocument.model_validate(d)
```

- [ ] **步骤 3：运行测试，确认失败。**
- [ ] **步骤 4：实现 `bible.py` 和 `episode.py`**：`NonEmptyStr` 定义在 `episode.py` 中，由 `bible.py` 导入；跨字段的规则用 `model_validator(mode="after")`。
- [ ] **步骤 5：运行测试，确认通过。**
- [ ] **步骤 6：更新 devlog，向用户汇报。**

---

### 任务 4：时长估算与编号生成

**文件**：新建 `schema/duration.py`、`schema/ids.py`、`tests/schema/test_duration_ids.py`

**接口**：
- `duration.py`：`CHARS_PER_SECOND: int = 4`；`count_speech_chars(text: str) -> int`；`estimate_speech_seconds(dialogues: Sequence[Dialogue]) -> float`（同一镜头所有台词的字数相加后除以 4）。
- `ids.py`：`make_id(prefix: str, seq: int, width: int = 2) -> str`；`next_seq_id(prefix: str, existing: Iterable[str], width: int = 2) -> str`，取已有编号中最大的序号加 1，没有已有编号时从 1 开始，忽略前缀不匹配的编号。
  - 镜头编号的用法：`next_seq_id(f"{scene_id}-K", 已有镜头编号)`；角色卡用 `"C"`，场景卡用 `"L"`，剧集用 `"E"`，场次用 `f"{episode_id}-S"`。

- [ ] **步骤 1：写失败测试**

```python
from novel2storyboard.schema.duration import count_speech_chars, estimate_speech_seconds
from novel2storyboard.schema.ids import make_id, next_seq_id
from novel2storyboard.schema.episode import Dialogue

def test_count_ignores_punctuation_and_spaces():
    assert count_speech_chars("这封信，你打算瞒我到什么时候？") == 13
    assert count_speech_chars("OK 2个！") == 4

def test_estimate_sums_all_dialogues():
    ds = [Dialogue(type="dialogue", speaker_id="C01", text="一二三四"),
          Dialogue(type="narration", speaker_id=None, text="五六七八")]
    assert estimate_speech_seconds(ds) == 2.0

def test_make_id():
    assert make_id("C", 1) == "C01"
    assert make_id("E01-S03-K", 5) == "E01-S03-K05"

def test_next_seq_id_uses_max_plus_one_not_count():
    assert next_seq_id("E01-S03-K", ["E01-S03-K01", "E01-S03-K05"]) == "E01-S03-K06"

def test_next_seq_id_empty_and_foreign_prefix():
    assert next_seq_id("C", []) == "C01"
    assert next_seq_id("E01-S03-K", ["E01-S04-K09"]) == "E01-S03-K01"

def test_next_seq_id_beyond_width():
    assert next_seq_id("C", ["C99"]) == "C100"
```

- [ ] **步骤 2：运行测试，确认失败。**
- [ ] **步骤 3：实现**：`next_seq_id` 用“前缀 + 纯数字”的正则（`re.escape(prefix) + r"(\d+)$"`）提取序号。
- [ ] **步骤 4：运行测试，确认通过。**
- [ ] **步骤 5：更新 devlog，向用户汇报。**

---

### 任务 5：解析 JSON，并把错误翻译成中文

**文件**：新建 `schema/parse.py`、`tests/schema/test_parse.py`

**接口**：
- 产出：`@dataclass(frozen=True) class ValidationIssue: code: str; where: str; message: str`。这个类也供任务 6、任务 7 使用，定义在 `parse.py` 中。
- 产出：`parse_episode_json(text: str) -> tuple[EpisodeDocument | None, list[ValidationIssue]]`。成功时返回 `(文档, [])`；失败时返回 `(None, 问题列表)`。
- `where` 是字段路径，比如 `episode.scenes[0].shots[0].shot_size`。
- `code` 的取值：`invalid_json`、`missing_field`、`unknown_field`、`invalid_choice`、`invalid_value`。
- 选项不合法时，`message` 必须包含错误的值，以及**全部合法值**，方便模型自行修复。
- 遇到无法识别的 Pydantic 错误类型，统一归为 `invalid_value`，`message` 用“字段 {where} 的值不合法：”加上 Pydantic 的原始说明。

- [ ] **步骤 1：写失败测试**

```python
import json
from novel2storyboard.schema.parse import parse_episode_json

def example_text(mutate=None) -> str:
    with open("tests/fixtures/example_episode.json", encoding="utf-8") as f:
        d = json.load(f)
    if mutate: mutate(d)
    return json.dumps(d, ensure_ascii=False)

def shot(d): return d["episode"]["scenes"][0]["shots"][0]

def test_valid_example_parses():
    doc, issues = parse_episode_json(example_text())
    assert doc is not None and issues == []

def test_broken_json():
    doc, issues = parse_episode_json("{不是 JSON")
    assert doc is None and issues[0].code == "invalid_json"

def test_invalid_choice_lists_all_valid_codes():
    doc, issues = parse_episode_json(example_text(lambda d: shot(d).update(shot_size="特写")))
    assert doc is None
    issue = issues[0]
    assert issue.code == "invalid_choice"
    assert issue.where == "episode.scenes[0].shots[0].shot_size"
    assert "特写" in issue.message and "close_up" in issue.message and "extreme_long" in issue.message

def test_missing_and_unknown_fields():
    def mutate(d):
        del shot(d)["keyframe"]; shot(d)["prompt"] = "x"
    _, issues = parse_episode_json(example_text(mutate))
    assert {i.code for i in issues} == {"missing_field", "unknown_field"}

def test_messages_are_chinese():
    _, issues = parse_episode_json(example_text(lambda d: shot(d).update(duration_sec=0)))
    assert issues and all(any("一" <= ch <= "鿿" for ch in i.message) for i in issues)
```

- [ ] **步骤 2：运行测试，确认失败。**
- [ ] **步骤 3：实现**：先用 `json.loads` 解析，失败返回 `invalid_json`；再调用 `EpisodeDocument.model_validate`，捕获 `ValidationError` 后遍历 `.errors()`，按 Pydantic 的错误类型 `missing`、`extra_forbidden`、`enum` 分别映射为 `missing_field`、`unknown_field`、`invalid_choice`。合法值从对应枚举类读取，不要硬编码。
- [ ] **步骤 4：运行测试，确认通过。**
- [ ] **步骤 5：更新 devlog，向用户汇报。**

---

### 任务 6：跨对象校验

**文件**：新建 `schema/validate.py`、`tests/schema/test_validate.py`

**接口**：
- 消费：`EpisodeDocument`、`StoryBible`、`ValidationIssue`、`estimate_speech_seconds`。
- 产出：`SourceIndex = dict[int, int]`，表示“章节号 → 该章的段落总数”。
- 产出：`validate_episode(doc: EpisodeDocument, bible: StoryBible, source_index: SourceIndex) -> list[ValidationIssue]`。全部通过时返回空列表。每个问题的 `where` 填镜头编号（场次级的问题填场次编号）。

| code | 规则 |
|---|---|
| `unknown_character` | 出镜角色不在角色卡中 |
| `unknown_speaker` | 台词说话人不在角色卡中 |
| `unknown_location` | 场次引用的场景不在场景卡中 |
| `unknown_outfit` | `outfit_id` 不属于该角色的服饰变体 |
| `speaker_not_on_screen` | 类型为 `dialogue` 的台词，说话人不在本镜头的出镜角色中 |
| `source_ref_out_of_range` | 章节不存在，或者段号超出该章的段落总数 |
| `duration_exceeds_max` | 时长超过 `settings.max_shot_duration_sec`；`message` 中包含“建议拆分” |
| `speech_exceeds_duration` | 台词估算时长大于 `duration_sec` |
| `duplicate_id` | 本集内场次编号或镜头编号重复 |
| `duplicate_order` | 同一场次内镜头的 `order` 重复，或同一集内场次的 `order` 重复 |
| `id_scene_mismatch` | 镜头编号不以所属场次编号加 `-K` 开头，或场次编号不以剧集编号加 `-S` 开头 |

- [ ] **步骤 1：写失败测试**（每条规则一个测试。用下面的辅助函数构造坏数据，以示例数据为基础修改。示例数据本身必须零问题。）

```python
import json, copy, pytest
from novel2storyboard.schema.bible import StoryBible
from novel2storyboard.schema.episode import EpisodeDocument
from novel2storyboard.schema.validate import validate_episode

SOURCE = {2: 20}

def load():
    with open("tests/fixtures/example_episode.json", encoding="utf-8") as f: ep = json.load(f)
    with open("tests/fixtures/example_bible.json", encoding="utf-8") as f: bible = json.load(f)
    return ep, bible

def codes(ep, bible, source=SOURCE):
    return {i.code for i in validate_episode(
        EpisodeDocument.model_validate(ep), StoryBible.model_validate(bible), source)}

def shot(ep): return ep["episode"]["scenes"][0]["shots"][0]

def test_example_has_no_issues():
    ep, bible = load(); assert codes(ep, bible) == set()

def test_unknown_character():
    ep, bible = load(); shot(ep)["characters"][0]["character_id"] = "C99"
    assert "unknown_character" in codes(ep, bible)

def test_speaker_not_on_screen():
    ep, bible = load(); shot(ep)["characters"] = shot(ep)["characters"][1:]  # 移除说话人 C01
    assert "speaker_not_on_screen" in codes(ep, bible)

def test_off_screen_speaker_is_fine():
    ep, bible = load(); shot(ep)["characters"] = shot(ep)["characters"][1:]
    shot(ep)["dialogues"][0]["type"] = "off_screen"
    assert codes(ep, bible) == set()

def test_source_ref_out_of_range():
    ep, bible = load(); shot(ep)["source_ref"]["paragraphs"] = [14, 21]
    assert "source_ref_out_of_range" in codes(ep, bible)
    ep, bible = load(); assert "source_ref_out_of_range" in codes(ep, bible, {1: 50})

def test_duration_exceeds_max_suggests_split():
    ep, bible = load(); shot(ep)["duration_sec"] = 9
    issues = validate_episode(EpisodeDocument.model_validate(ep), StoryBible.model_validate(bible), SOURCE)
    assert any(i.code == "duration_exceeds_max" and "建议拆分" in i.message for i in issues)

def test_speech_exceeds_duration():
    ep, bible = load(); shot(ep)["duration_sec"] = 3  # 13 个字约需 3.25 秒
    assert "speech_exceeds_duration" in codes(ep, bible)

def test_duplicate_shot_id_and_order():
    ep, bible = load()
    shots = ep["episode"]["scenes"][0]["shots"]; shots.append(copy.deepcopy(shots[0]))
    assert {"duplicate_id", "duplicate_order"} <= codes(ep, bible)

def test_shot_id_must_match_scene():
    ep, bible = load(); shot(ep)["shot_id"] = "E01-S04-K05"
    assert "id_scene_mismatch" in codes(ep, bible)
```

另外补充 `unknown_speaker`、`unknown_location`、`unknown_outfit` 三个测试，写法相同：分别把说话人改成 `C99`、把场次的 `location_id` 改成 `L99`、把出镜角色的 `outfit_id` 改成不存在的值。

- [ ] **步骤 2：运行测试，确认失败。**
- [ ] **步骤 3：实现**：每条规则写成一个独立的小函数，`validate_episode` 依次调用并合并结果，这样单个文件也能控制在 300 行以内。
- [ ] **步骤 4：运行测试，确认通过。**
- [ ] **步骤 5：更新 devlog，向用户汇报。**

---

### 任务 7：降级保底镜头

**文件**：新建 `schema/fallback.py`、`tests/schema/test_fallback.py`；修改 `schema/__init__.py`，对外导出所有公共名称。

**接口**：
- 产出：`PLACEHOLDER = "【待人工补充】"`、`FALLBACK_NO_DIALOGUE_SEC = 3`。
- 产出：`make_fallback_shot(*, shot_id: str, order: int, source_ref: SourceRef, source_excerpt: str, reasons: list[str], characters: list[ShotCharacter] | None = None, dialogues: list[Dialogue] | None = None) -> Shot`。
  - 保底值：`shot_size=medium`、`camera_angle=eye_level`、`camera_movement=static`、`beat=setup`；`summary`、`keyframe`、`action` 都填 `PLACEHOLDER`；`status=needs_human`；`edited_by_human=False`。
  - `issues` = `reasons` 的全部内容，最后追加一条 `"原文：" + source_excerpt`。
  - `duration_sec`：有台词时取估算时长向上取整（最小为 1）；没有台词时取 3。

- [ ] **步骤 1：写失败测试**

```python
from novel2storyboard.schema.fallback import make_fallback_shot, PLACEHOLDER
from novel2storyboard.schema.episode import SourceRef, Dialogue

def make(**kw):
    base = dict(shot_id="E01-S03-K05", order=5,
                source_ref=SourceRef(chapter=2, paragraphs=(14, 16)),
                source_excerpt="林晚推门而入……", reasons=["连续 2 次输出不合格：缺少 keyframe"])
    base.update(kw); return make_fallback_shot(**base)

def test_fallback_defaults_and_flag():
    s = make()
    assert (s.shot_size, s.camera_angle, s.camera_movement, s.beat) == (
        "medium", "eye_level", "static", "setup")
    assert s.keyframe == s.action == s.summary == PLACEHOLDER
    assert s.status == "needs_human" and s.edited_by_human is False
    assert s.issues[0].startswith("连续 2 次") and s.issues[-1] == "原文：林晚推门而入……"
    assert s.duration_sec == 3

def test_fallback_duration_from_dialogue():
    d = Dialogue(type="dialogue", speaker_id="C01", text="这封信，你打算瞒我到什么时候？")  # 13 字
    assert make(dialogues=[d]).duration_sec == 4
```

- [ ] **步骤 2：运行测试，确认失败。**
- [ ] **步骤 3：实现 `make_fallback_shot`，并在 `schema/__init__.py` 中导出所有公共名称。**
- [ ] **步骤 4：运行全部测试和代码检查**

运行：`uv run pytest` 和 `uv run ruff check .`
预期：全部通过，ruff 无报错。

- [ ] **步骤 5：收尾**：更新 devlog 和 `AGENTS.md` 的目录结构；用 `requesting-code-review` 技能对整个分镜格式模块做一次审查，结论如实汇报给用户。
