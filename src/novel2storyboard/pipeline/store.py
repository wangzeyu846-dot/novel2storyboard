"""运行目录：一个作品的全部产物、调用记录和流程状态（设计文档 7.4）。

每个节点的输入输出都落盘，才能从任意节点重跑、只重跑受影响的部分、在评测时复用中间结果。
目录结构：
    <root>/<key>.json           节点产物，比如 n1/ch01.json、n5/E01.json
    <root>/calls/<key>.<n>.json 每次模型调用的记录
    <root>/state.json           每个产物的状态
"""

import hashlib
import json
import os
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from novel2storyboard.schema.common import StrictModel, ValidationIssue
from novel2storyboard.schema.feedback import format_issues
from novel2storyboard.schema.parse import parse_json_as

# 产物的键（也就是运行目录里的相对路径，不含 .json）
SOURCE = "source"  # 预处理后的原文
SETTINGS = "settings"  # 项目设置：画幅、单镜头时长上限
BIBLE_DRAFT = "n2/bible_draft"  # 设定库草稿，作者在审核点 1 编辑
PLAN_DRAFT = "n3/plan_draft"  # 分集计划草稿，作者在审核点 1 编辑
BIBLE = "review1/bible"  # 确认后的正式设定库，只由确认命令生成
PLAN = "review1/plan"  # 确认后的正式分集计划
POINTS = "review1/points"  # 确认时的全部情节点快照，第二段只读它


def chapter_key(chapter: int) -> str:
    return f"n1/ch{chapter:02d}"


def script_key(episode_id: str) -> str:
    return f"n4/{episode_id}"


def board_key(episode_id: str) -> str:
    return f"n5/{episode_id}"


def pristine_key(episode_id: str) -> str:
    """分镜的原始输出，不允许修改，用来判断哪些镜头被人工改过。"""
    return f"n5/{episode_id}.pristine"


def fingerprint(value: Any) -> str:
    """内容指纹：内容相同则指纹相同，与字段顺序、排版无关。"""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class Status(StrEnum):
    PENDING = "pending"  # 未开始
    RUNNING = "running"  # 进行中
    DONE = "done"  # 已完成
    AWAITING_REVIEW = "awaiting_review"  # 等待审核
    APPROVED = "approved"  # 已确认
    FAILED = "failed"  # 失败


# 状态的中文说法：命令行 status 和审核界面共用，两边才不会说得不一样
STATUS_LABELS = {
    Status.PENDING: "未开始",
    Status.RUNNING: "进行中",
    Status.DONE: "已完成",
    Status.AWAITING_REVIEW: "等待审核",
    Status.APPROVED: "已确认",
    Status.FAILED: "失败",
}
DEGRADED_FLAG = "（降级，需人工处理）"


class UnitState(StrictModel):
    """一个产物的状态。“已过期”是独立于 status 的标记：产物可以既“已确认”又“已过期”。"""

    status: Status = Status.PENDING
    input_fingerprint: str | None = None  # 生成它时实际读入内容的指纹，用来判断是否过期
    written_fingerprint: str | None = None  # 程序写入时的内容指纹，用来发现人工改动
    stale_reason: str | None = None  # 非空即“已过期”
    degraded: bool = False
    warnings: list[str] = Field(default_factory=list)
    failure: str | None = None


class ArtifactError(Exception):
    """产物文件不存在或内容不合格。信息为中文；issues 是逐条的问题。"""

    def __init__(self, message: str, issues: Sequence[ValidationIssue] = ()):
        super().__init__(message)
        self.issues = list(issues)


class RunStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._state_path = self.root / "state.json"

    # ---- 产物 ----

    def path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def write(
        self,
        key: str,
        artifact: BaseModel,
        *,
        input_fingerprint: str,
        status: Status = Status.DONE,
        degraded: bool = False,
        warnings: Sequence[str] = (),
    ) -> None:
        """写入产物并更新状态。重新写入会清除过期标记和失败原因。"""
        self._write_text(self.path(key), artifact.model_dump_json(indent=2))
        states = self._load_states()
        states[key] = UnitState(
            status=status,
            input_fingerprint=input_fingerprint,
            written_fingerprint=fingerprint(artifact),
            degraded=degraded,
            warnings=list(warnings),
        )
        self._save_states(states)
        from novel2storyboard.observations.generation import artifact_saved

        artifact_saved(key, artifact, states[key].written_fingerprint, degraded)

    def write_as_author(self, key: str, artifact: BaseModel) -> None:
        """只写文件内容，不改 state.json：等同作者手改文件，程序据写入指纹识别人工修改。"""
        self._write_text(self.path(key), artifact.model_dump_json(indent=2))

    def read_text(self, key: str) -> str:
        try:
            return self.path(key).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ArtifactError(f"产物文件不存在：{self.path(key)}") from None

    def read[T: BaseModel](self, key: str, model_cls: type[T]) -> T:
        artifact, issues = parse_json_as(model_cls, self.read_text(key))
        if artifact is None:
            raise ArtifactError(
                f"产物文件 {self.path(key)} 的内容有问题：\n{format_issues(issues)}", issues
            )
        return artifact

    def is_modified(self, key: str) -> bool:
        """文件内容是否和程序写入时不同（只换排版不算）。"""
        try:
            current = fingerprint(json.loads(self.read_text(key)))
        except (ArtifactError, ValueError, RecursionError):
            return True
        return current != self.state(key).written_fingerprint

    # ---- 状态 ----

    def state(self, key: str) -> UnitState:
        return self._load_states().get(key, UnitState())

    def keys(self, prefix: str = "") -> list[str]:
        return sorted(key for key in self._load_states() if key.startswith(prefix))

    def set_status(self, key: str, status: Status, *, failure: str | None = None) -> None:
        self._update(key, status=status, failure=failure)

    def set_input_fingerprint(self, key: str, value: str) -> None:
        self._update(key, input_fingerprint=value)

    def mark_stale(self, key: str, reason: str) -> None:
        self._update(key, stale_reason=reason)

    def clear_stale(self, key: str) -> None:
        self._update(key, stale_reason=None)

    def _update(self, key: str, **changes: Any) -> None:
        states = self._load_states()
        states[key] = states.get(key, UnitState()).model_copy(update=changes)
        self._save_states(states)

    def _load_states(self) -> dict[str, UnitState]:
        if not self._state_path.is_file():
            return {}
        raw = json.loads(self._state_path.read_text(encoding="utf-8"))
        return {key: UnitState.model_validate(value) for key, value in raw.items()}

    def _save_states(self, states: dict[str, UnitState]) -> None:
        payload = {key: state.model_dump(mode="json") for key, state in sorted(states.items())}
        self._write_text(self._state_path, json.dumps(payload, ensure_ascii=False, indent=2))

    # ---- 调用记录 ----

    def record_call(self, key: str, record: dict[str, Any]) -> str:
        calls = self.root / "calls"
        name = key.replace("/", "__")
        index = len(list(calls.glob(f"{name}.*.json"))) + 1 if calls.is_dir() else 1
        text = json.dumps(record, ensure_ascii=False, indent=2)
        self._write_text(calls / f"{name}.{index:03d}.json", text)
        return f"{name}.{index:03d}.json"

    def total_cost(self) -> float:
        """到目前为止所有模型调用的估算费用（元）。"""
        calls = self.root / "calls"
        if not calls.is_dir():
            return 0.0
        return sum(
            json.loads(path.read_text(encoding="utf-8")).get("cost", 0.0)
            for path in calls.glob("*.json")
        )

    @staticmethod
    def _write_text(path: Path, text: str) -> None:
        """先写临时文件再改名：写到一半中断时，不会留下半个文件。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
