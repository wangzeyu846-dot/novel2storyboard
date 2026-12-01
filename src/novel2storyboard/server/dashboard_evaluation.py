"""历史评测摘要的数据格式与只读入口。桌面读取无需加载评测执行模块。"""

import json
import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

SNAPSHOT_NAME = "dashboard-summary.json"
SNAPSHOT_BYTES = 1024 * 1024
TOO_LARGE_MESSAGE = "记录过多，暂无法完整统计"
MISSING_EVIDENCE = "缺少可核验的原始分子或分母"
MISSING_IDENTITY = "缺少可核验的历史版本或评委身份"
NO_SAMPLES = "没有有效样本"
NO_PAIRS = "没有可比较的有效配对"
EXCLUDED_SCORES = "已排除状态非正常或本维度缺少有效整数评分的样本"
GROUP_ONLY_LIMIT = (
    "评委模型与评测集、评分卡指纹缺失时标为未知。分数只在本组内有效，不能与其他组比较或合并。"
)
HISTORICAL = "历史评测数据，不代表当前作品的质量评分。"
AI_ANNOTATION = "AI 助手代标注，非作者本人评分。"
SMALL_SAMPLE = "历史校准为小样本，一致率仅作参考。"
JUDGE_REPEAT = "评委重复评分用于核对评委自身的一致性。"
SCORING_IDENTITY_FIELDS = (
    "dataset_fingerprint",
    "rubric_version",
    "rubric_fingerprint",
    "experiment",
    "config_version",
    "repeat",
    "judge_model",
)

_GENERATION_KEYS = ("generation_retry_rate", "generation_first_pass_rate")
PROGRAM_KEYS = {
    "n1": ("paragraph_coverage", "quote_found_ratio", *_GENERATION_KEYS),
    "n2": ("inferred_ratio", *_GENERATION_KEYS),
    "n3": ("episode_chars_in_target", "core_points_dropped", *_GENERATION_KEYS),
    "n4": ("verbatim_line_ratio", "dialogue_chars_in_target", *_GENERATION_KEYS),
    "n5": ("duration_in_target", "shots_in_target", "padded_shot_ratio", *_GENERATION_KEYS),
}
SCORE_KEYS = {
    "n1": ("accuracy", "completeness"),
    "n2": ("basis_honesty",),
    "n3": ("selection", "hook_concrete", "hook_boundary", "synopsis_facts"),
    "n4": ("faithful", "playable", "narration"),
    "n5": ("one_beat", "drawable", "faithful"),
}
_UNKNOWN_REASONS = {
    "dataset_name": "缺少历史评测集名称",
    "dataset_version": "缺少历史评测集版本",
    "dataset_fingerprint": "缺少历史评测集冻结指纹",
    "node": "缺少被评节点",
    "rubric_version": "缺少历史评分卡版本",
    "rubric_fingerprint": "缺少历史评分卡内容指纹",
    "experiment": "缺少历史实验版本标识",
    "config_version": "缺少历史配置版本",
    "repeat": "缺少重复运行编号",
    "judge_model": "缺少历史评委模型",
    "data_date": "缺少历史评测数据日期",
    "annotation_source": "缺少校准标注来源",
    "sample_count": "缺少可核验的样本数",
}

SHA256 = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Identifier = Annotated[
    str,
    StringConstraints(max_length=64, pattern=r"^[\p{Han}A-Za-z0-9][\p{Han}A-Za-z0-9_.-]*$"),
]
Count = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(gt=0)]
MetricState = Literal["ok", "partial", "empty", "unknown", "unrecorded"]
CalibrationKind = Literal["label_agreement", "judge_repeat"]
EvaluationVariant = Literal[
    "frozen", "rubric_v2", "rubric_v2_repeat", "n3_v4", "n3_v5", "pipeline", "baseline"
]
JudgeNode = Literal["judge", "judge_cross"]


class _SnapshotModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class SnapshotSource(_SnapshotModel):
    sha256: SHA256
    size_bytes: Count


class EvaluationIdentity(_SnapshotModel):
    dataset_name: Identifier | None = None
    dataset_version: Identifier | None = None
    dataset_fingerprint: SHA256 | None = None
    node: Literal["n1", "n2", "n3", "n4", "n5"] | None = None
    rubric_version: Positive | None = None
    rubric_fingerprint: SHA256 | None = None
    experiment: Identifier | None = None
    config_version: Identifier | None = None
    repeat: Positive | None = None
    judge_model: Identifier | None = None
    data_date: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")] | None = None
    annotation_source: Literal["author", "ai_assisted"] | None = None

    @field_validator(
        "dataset_name", "dataset_version", "experiment", "config_version", "judge_model"
    )
    @classmethod
    def validate_identifier(cls, value: str | None) -> str | None:
        prefixes = ("sk-", "sk_", "ghp_", "github_pat_", "akia", "xox", "aiza", "eyj")
        if value is not None and value.lower().startswith(prefixes):
            raise ValueError("标识包含不允许的凭据前缀")
        return value

    @field_validator("data_date")
    @classmethod
    def validate_date(cls, value: str | None) -> str | None:
        if value is not None:
            date.fromisoformat(value)
        return value

    @model_validator(mode="after")
    def require_explicit_nulls(self, info: ValidationInfo) -> Self:
        if info.context and set(type(self).model_fields) != self.model_fields_set:
            raise ValueError("评测组身份字段必须齐全，未知字段写 null")
        return self


def can_display_judge(identity: EvaluationIdentity, variant: EvaluationVariant | None) -> bool:
    return variant is not None and all(
        getattr(identity, field) is not None
        for field in ("dataset_name", "node", "rubric_version", "experiment", "repeat")
    )


class EvaluationMetric(_SnapshotModel):
    state: MetricState
    numerator: Count | None = None
    denominator: Count | None = None
    excluded_count: Count | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def validate_state(self) -> Self:
        match self.state:
            case "ok":
                valid = self.denominator and self.numerator is not None and self.reason is None
            case "partial":
                valid = (
                    self.numerator is not None
                    and self.excluded_count
                    and (
                        (self.denominator and self.reason == MISSING_EVIDENCE)
                        or (self.denominator is not None and self.reason == EXCLUDED_SCORES)
                    )
                )
            case "empty" | "unrecorded":
                expected = NO_SAMPLES if self.state == "empty" else NO_PAIRS
                valid = self.numerator == self.denominator == 0 and self.reason == expected
            case "unknown":
                valid = self.numerator is self.denominator is None and self.reason in {
                    MISSING_EVIDENCE,
                    MISSING_IDENTITY,
                }
        if not valid:
            raise ValueError("指标状态、分子分母与缺失原因不一致")
        return self


class EvaluationGroup(_SnapshotModel):
    identity: EvaluationIdentity
    variant: EvaluationVariant | None = Field(default=None, exclude_if=lambda value: value is None)
    judge_node: JudgeNode | None = Field(default=None, exclude_if=lambda value: value is None)
    calibration_kind: CalibrationKind | None = Field(
        default=None, exclude_if=lambda kind: kind is None
    )
    sample_count: Count | None
    source_sha256s: Annotated[list[SHA256], Field(min_length=1)]
    program: dict[str, EvaluationMetric]
    judge: dict[str, EvaluationMetric]
    exact: dict[str, EvaluationMetric]
    within_one: dict[str, EvaluationMetric]
    rubric_version_label: str = ""
    unknown_reasons: dict[str, str] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_group(self, info: ValidationInfo) -> Self:
        metadata = {**self.identity.model_dump(), "sample_count": self.sample_count}
        reasons = {
            name: _UNKNOWN_REASONS[name] for name, value in metadata.items() if value is None
        }
        version = self.identity.rubric_version
        version_label = f"第 {version} 版" if version else "未知版本"
        limitations = [HISTORICAL]
        source = self.identity.annotation_source
        if self.calibration_kind == "label_agreement" and source == "author":
            raise ValueError("历史代标校准与作者本人评分的说明冲突")
        if source == "ai_assisted" or self.calibration_kind == "label_agreement":
            limitations.append(AI_ANNOTATION)
        if self.calibration_kind == "judge_repeat":
            limitations.append(JUDGE_REPEAT)
        if source is not None or self.calibration_kind is not None:
            limitations.append(SMALL_SAMPLE)
        eligible = can_display_judge(self.identity, self.variant)
        if eligible:
            limitations.append(GROUP_ONLY_LIMIT)
        for name, expected in (
            ("rubric_version_label", version_label),
            ("unknown_reasons", reasons),
            ("limitations", limitations),
        ):
            if info.context and name not in self.model_fields_set:
                raise ValueError("评测组说明字段缺失")
            if name in self.model_fields_set:
                if getattr(self, name) != expected:
                    raise ValueError("评测组说明与已知元数据不一致")
            else:
                object.__setattr__(self, name, expected)
        self._validate_metrics(eligible)
        return self

    def _validate_metrics(self, eligible: bool) -> None:
        node = self.identity.node or ""
        scores = set(SCORE_KEYS.get(node, ()))
        if self.program.keys() - set(PROGRAM_KEYS.get(node, _GENERATION_KEYS)):
            raise ValueError("程序指标不在该节点的白名单内")
        if (self.judge.keys() | self.exact.keys() | self.within_one.keys()) - scores:
            raise ValueError("评分维度不在该节点的白名单内")
        if self.exact.keys() != self.within_one.keys():
            raise ValueError("一致率必须同时声明两个口径")
        if self.calibration_kind == "judge_repeat" and any(
            metric.state != "unknown" for metric in self.exact.values()
        ):
            raise ValueError("评委重复评分不能作为独立标注配对")
        if any(metric.state != "unknown" for metric in self.exact.values()) and (
            self.identity.annotation_source is None
            or any(getattr(self.identity, field) is None for field in SCORING_IDENTITY_FIELDS)
        ):
            raise ValueError("一致率缺少可核验的历史身份或标注来源")
        for table in (self.program, self.exact, self.within_one):
            if any(m.reason == EXCLUDED_SCORES for m in table.values()):
                raise ValueError("评分样本排除说明只能用于评委维度均分")
            if any(m.denominator and m.numerator > m.denominator for m in table.values()):
                raise ValueError("比例分子超过分母")
        self._validate_judge(eligible)
        for key, exact in self.exact.items():
            within = self.within_one[key]
            judge = self.judge.get(key)
            # 配对身份完整但缺少均分所需字段时，配对数仍可用总样本数核验。
            pair_limit = self.sample_count if not eligible else (judge.denominator if judge else 0)
            if (
                exact.state != within.state
                or exact.denominator != within.denominator
                or exact.excluded_count != within.excluded_count
                or (exact.numerator is not None and exact.numerator > within.numerator)
                or (exact.denominator and exact.denominator > (pair_limit or 0))
            ):
                raise ValueError("两个一致率的有效配对范围不一致")

    def _validate_judge(self, eligible: bool) -> None:
        for metric in self.judge.values():
            if metric.state == "unknown":
                if eligible and self.sample_count is not None:
                    raise ValueError("评委维度已有样本数，须声明有效及排除数")
                continue
            if not eligible:
                raise ValueError("评委维度均分缺少可核验的组身份")
            if metric.state not in ("ok", "partial", "empty"):
                raise ValueError("评委维度均分的状态无效")
            count, excluded = metric.denominator, metric.excluded_count
            if (
                excluded is None
                or count + excluded != self.sample_count
                or not count <= metric.numerator <= 5 * count
                or (metric.state == "partial" and metric.reason != EXCLUDED_SCORES)
                or (metric.state != "partial" and excluded != 0)
            ):
                raise ValueError("有效评分数、排除数或评分总和超出允许范围")


class EvaluationSnapshot(_SnapshotModel):
    schemaVersion: Literal[1]
    sources: list[SnapshotSource]
    groups: list[EvaluationGroup]

    @field_validator("schemaVersion", mode="before")
    @classmethod
    def validate_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("评测摘要版本必须是整数")
        return value

    @model_validator(mode="after")
    def validate_provenance(self) -> Self:
        sources = {source.sha256 for source in self.sources}
        if len(sources) != len(self.sources):
            raise ValueError("评测摘要包含重复来源")
        for group in self.groups:
            hashes = set(group.source_sha256s)
            if not hashes <= sources or len(hashes) != len(group.source_sha256s):
                raise ValueError("评测组引用了未知或重复的来源")
        return self


@dataclass(frozen=True)
class EvaluationRead:
    state: Literal["ok", "unavailable"]
    snapshot: EvaluationSnapshot | None = None
    reason: str | None = None


class _SnapshotTooLarge(ValueError):
    """区分容量上限与格式损坏，页面可以准确说明不可用原因。"""


def _read_snapshot(root: Path | None) -> bytes:
    if root is None or not root.is_absolute() or ".." in root.parts:
        raise ValueError("评测摘要根目录无效")
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open(root.anchor, flags)
        stack.callback(os.close, parent)
        for part in root.parts[1:]:
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(SNAPSHOT_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as file:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise ValueError("评测摘要不是独立普通文件")
            if before.st_size > SNAPSHOT_BYTES:
                raise _SnapshotTooLarge
            raw = file.read(SNAPSHOT_BYTES + 1)
            after = os.fstat(fd)
            if (
                len(raw) != after.st_size
                or len(raw) > SNAPSHOT_BYTES
                or after.st_nlink != 1
                or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            ):
                raise ValueError("评测摘要在读取期间发生变化")
            return raw


def _unique_fields(fields: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(fields)
    if len(result) != len(fields):
        raise ValueError("评测摘要包含重复字段")
    return result


class DashboardEvaluationService:
    def __init__(self, resource_root: Path | None):
        self.resource_root = resource_root

    def read(self) -> EvaluationRead:
        try:
            raw = _read_snapshot(self.resource_root)
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
            snapshot = EvaluationSnapshot.model_validate(data, context={"stored_snapshot": True})
        except _SnapshotTooLarge:
            return EvaluationRead("unavailable", reason=TOO_LARGE_MESSAGE)
        except (OSError, RecursionError, ValidationError, ValueError):
            return EvaluationRead("unavailable", reason="评测数据不可用，请检查随附资源。")
        return EvaluationRead("ok", snapshot)
