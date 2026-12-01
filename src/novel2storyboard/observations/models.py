"""版本 1 事件：只允许结构化元数据，不接收可自由扩展的载荷。"""

import json
import re
from typing import Annotated, Literal, Self

from pydantic import Field, TypeAdapter, model_validator

from .types import (
    Amount,
    Count,
    Envelope,
    GapReason,
    Identifier,
    LegacyCall,
    ModelName,
    Node,
    PositiveCount,
    PriceSnapshot,
    ProblemCode,
    Revision,
    TargetId,
    Trigger,
    UnitKey,
    UtcTime,
)


class BatchStarted(Envelope):
    event_type: Literal["batch_started"]
    batch_id: Identifier
    job_id: Identifier
    trigger: Trigger


class BatchFinished(Envelope):
    event_type: Literal["batch_finished"]
    batch_id: Identifier
    outcome: Literal["completed", "failed", "cancelled"]
    failure_reason: (
        Literal["budget_limit", "model_failure", "invalid_content", "save_failure", "unknown"]
        | None
    ) = None

    @model_validator(mode="after")
    def failure_category(self) -> Self:
        if (self.outcome == "failed") != (self.failure_reason is not None):
            raise ValueError("仅失败批次需要固定失败类别")
        return self


class UnitEvent(Envelope):
    generation_id: Identifier
    batch_id: Identifier
    unit_key: UnitKey
    node: Node

    @model_validator(mode="after")
    def matching_node(self) -> Self:
        if not self.unit_key.startswith(self.node + "/"):
            raise ValueError("单元与节点不一致")
        return self


class GenerationStarted(UnitEvent):
    event_type: Literal["generation_started"]
    trigger: Trigger


class GenerationFinished(UnitEvent):
    event_type: Literal["generation_finished"]
    outcome: Literal["saved", "failed", "cancelled"]
    elapsed_ms: Amount
    content_attempts_started: Count
    content_attempts_finished: Count
    selected_content_attempt_id: Identifier | None
    repair_finished: bool
    exhausted: bool | None
    artifact_saved: bool
    artifact_revision: Revision | None
    fallback_unit_count: Annotated[int, Field(ge=0, le=1)] | None
    fallback_shot_count: Count | None
    output_shot_count: Count | None
    fallback_reason: (
        Literal["none", "upstream_placeholder", "repair_exhausted", "invalid_shots"] | None
    )

    @model_validator(mode="after")
    def consistent_completion(self) -> Self:
        if self.content_attempts_finished > self.content_attempts_started:
            raise ValueError("完成尝试不能多于开始尝试")
        if self.content_attempts_finished == 0 and self.selected_content_attempt_id is not None:
            raise ValueError("无已完成尝试时不能选中内容尝试")
        if not self.repair_finished and self.exhausted is not None:
            raise ValueError("未完成修复时是否耗尽必须未知")
        if self.repair_finished and self.exhausted is None:
            raise ValueError("完成修复必须说明是否耗尽")
        if self.artifact_saved != (self.outcome == "saved"):
            raise ValueError("保存事实与结果不一致")
        if self.artifact_saved:
            if self.artifact_revision is None or self.fallback_unit_count is None:
                raise ValueError("成功保存缺少版本或保底事实")
            if self.fallback_reason is None:
                raise ValueError("成功保存缺少保底类别")
            if bool(self.fallback_unit_count) != (self.fallback_reason != "none"):
                raise ValueError("保底类别与单元计数不一致")
        elif any(
            value is not None
            for value in (
                self.artifact_revision,
                self.fallback_unit_count,
                self.fallback_shot_count,
                self.output_shot_count,
                self.fallback_reason,
            )
        ):
            raise ValueError("未保存不能声称已落盘的产物事实")
        if (self.fallback_shot_count is None) != (self.output_shot_count is None):
            raise ValueError("镜头计数须同时已知或未知")
        if self.fallback_shot_count is not None:
            if self.fallback_shot_count > self.output_shot_count:
                raise ValueError("保底镜头不能多于输出")
            if self.fallback_shot_count and not self.fallback_unit_count:
                raise ValueError("保底镜头必须属于保底单元")
        return self


class ContentAttempt(UnitEvent):
    content_attempt_id: Identifier
    attempt_index: PositiveCount
    model: ModelName
    prompt_version: PositiveCount


class ContentAttemptStarted(ContentAttempt):
    event_type: Literal["content_attempt_started"]


class ContentAttemptFinished(ContentAttempt):
    event_type: Literal["content_attempt_finished"]
    outcome: Literal["checked", "unchecked"]
    program_repaired: bool | None
    hard_issue_count: Count | None
    soft_issue_count: Count | None
    problem_codes: Annotated[list[ProblemCode], Field(max_length=32)]

    @model_validator(mode="after")
    def checked_facts(self) -> Self:
        facts = (self.program_repaired, self.hard_issue_count, self.soft_issue_count)
        if self.outcome == "unchecked":
            if any(value is not None for value in facts) or self.problem_codes:
                raise ValueError("未检查的内容不能声称有检查结果")
        elif any(value is None for value in facts):
            raise ValueError("已检查的内容缺少检查结果")
        elif self.hard_issue_count + self.soft_issue_count == 0 and self.problem_codes:
            raise ValueError("无问题时不能包含问题类别")
        return self


class LogicalCall(Envelope):
    logical_call_id: Identifier
    content_attempt_id: Identifier


class LogicalCallStarted(LogicalCall):
    event_type: Literal["logical_call_started"]
    started_at: UtcTime


class LogicalCallFinished(LogicalCall):
    event_type: Literal["logical_call_finished"]
    started_at: UtcTime
    finished_at: UtcTime
    request_count: Count
    network_retry_count: Count
    elapsed_ms: Amount
    outcome: Literal["returned", "failed"]

    @model_validator(mode="after")
    def actual_requests(self) -> Self:
        if self.network_retry_count != max(self.request_count - 1, 0):
            raise ValueError("重试数与实际请求数不一致")
        if self.outcome == "returned" and self.request_count == 0:
            raise ValueError("返回响应至少需要一次实际请求")
        return self


class ResponseRecorded(LogicalCall):
    event_type: Literal["response_recorded"]
    response_id: Identifier
    legacy_call: LegacyCall
    usage_available: bool
    input_tokens: Count | None
    output_tokens: Count | None
    estimated_cost: Amount | None
    currency: Literal["CNY"]
    price_snapshot: PriceSnapshot | None
    model: ModelName
    execution_mode: Literal["real", "simulated", "unknown"]

    @model_validator(mode="after")
    def usage_facts(self) -> Self:
        if self.source == "fixture" and self.execution_mode != "simulated":
            raise ValueError("免费夹具必须标为模拟来源")
        tokens = (self.input_tokens, self.output_tokens)
        if self.usage_available:
            if any(value is None for value in tokens):
                raise ValueError("已知用量缺少 token")
        elif any(value is not None for value in (*tokens, self.estimated_cost)):
            raise ValueError("未知用量不能补零或估算")
        if self.estimated_cost is not None and self.price_snapshot is None:
            raise ValueError("估算缺少当次单价")
        return self


class AuthorOperation(Envelope):
    operation_id: Identifier
    target_kind: Literal["review1", "character", "location", "plot", "episode", "scene", "shot"]
    target_id: TargetId
    action: Literal["save", "handle", "delete", "approve", "reopen"]

    @model_validator(mode="after")
    def matching_target(self) -> Self:
        patterns = {
            "review1": r"review1|bible_draft|plan_draft",
            "character": r"C[0-9]{2,6}",
            "location": r"L[0-9]{2,6}",
            "plot": r"P[0-9]{2,6}-[0-9]{2,6}",
            "episode": r"E[0-9]{2,6}",
            "scene": r"E[0-9]{2,6}-S[0-9]{2,6}",
            "shot": r"E[0-9]{2,6}-S[0-9]{2,6}-K[0-9]{2,6}",
        }
        if re.fullmatch(patterns[self.target_kind], self.target_id) is None:
            raise ValueError("目标类别与标识不一致")
        return self


class AuthorOperationStarted(AuthorOperation):
    event_type: Literal["author_operation_started"]


class AuthorOperationFinished(AuthorOperation):
    event_type: Literal["author_operation_finished"]
    outcome: Literal["committed", "failed"]
    has_content_change: bool | None

    @model_validator(mode="after")
    def committed_change(self) -> Self:
        if self.outcome == "failed" and self.has_content_change is not None:
            raise ValueError("失败操作不能声称保存了内容变化")
        if self.outcome == "committed" and self.has_content_change is None:
            raise ValueError("成功操作必须说明是否有内容变化")
        return self


class RecordingGap(Envelope):
    event_type: Literal["recording_gap"]
    reason: GapReason
    dropped_count: PositiveCount


Event = Annotated[
    BatchStarted
    | BatchFinished
    | GenerationStarted
    | GenerationFinished
    | ContentAttemptStarted
    | ContentAttemptFinished
    | LogicalCallStarted
    | LogicalCallFinished
    | ResponseRecorded
    | AuthorOperationStarted
    | AuthorOperationFinished
    | RecordingGap,
    Field(discriminator="event_type"),
]
EVENT_ADAPTER = TypeAdapter(Event)


def parse_event(data: object) -> Event:
    # 再验证实例，避免 model_construct 或事后修改嵌套字段绕过白名单。
    if isinstance(data, Envelope):
        data = data.model_dump(by_alias=True, warnings=False)
    return EVENT_ADAPTER.validate_python(data)


def encode_event(event: Event) -> bytes:
    valid = parse_event(event)
    return (
        json.dumps(
            valid.model_dump(by_alias=True, warnings=False),
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        + "\n"
    ).encode()
