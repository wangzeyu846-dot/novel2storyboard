"""仅计算捕获到的事实；不从现有正文、文件时间或邻近记录补造历史。"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from novel2storyboard.observations.models import Event, parse_event
from novel2storyboard.server.dashboard_models import (
    CapturedProject,
    Coverage,
    Metric,
    ProjectReport,
    State,
)

BEIJING = ZoneInfo("Asia/Shanghai")
HISTORICAL = "历史累计：新记录与来源未知旧记录，显式关联去重"
LEGACY_CALL = "旧记录，来源与日期未知"
CREDENTIAL_PREFIXES = ("sk-", "sk_", "ghp_", "github_pat_", "akia", "xox", "aiza", "eyj")
IDENTITY = ("project_id", "recording_session_id", "source")
UNIT = ("batch_id", "generation_id", "unit_key", "node")
ATTEMPT = (*UNIT, "content_attempt_id", "attempt_index", "model", "prompt_version")
AUTHOR = ("operation_id", "target_kind", "target_id", "action")
KINDS = {
    "batch": "batch_id",
    "generation": "generation_id",
    "content_attempt": "content_attempt_id",
    "logical_call": "logical_call_id",
    "author_operation": "operation_id",
    "response": "response_id",
}


def metric(
    total: float,
    known: int,
    unknown: int | None = 0,
    *,
    denominator=None,
    calculation="sum",
    unit="次",
    base="ok",
    note="仅代表已记录集合，观察可能整批丢失，不能证明全部历史均已记录。",
    source="新观察",
) -> Metric:
    uncertain = unknown is None or unknown > 0
    if known:
        state = "partial" if uncertain else "ok"
        value = total if calculation == "sum" else total / denominator if denominator else None
        if value is None and not uncertain:
            state = "empty"
    else:
        value = None
        state = "unknown" if uncertain else "empty" if base == "ok" else base
    return Metric(
        value,
        unit,
        total if known or base == "ok" else None,
        denominator,
        known,
        unknown,
        state,
        source,
        note,
        calculation,
    )


def same(a: Event | None, b: Event | None, fields: tuple[str, ...] = ()) -> bool:
    return bool(
        a is not None
        and b is not None
        and all(getattr(a, k) == getattr(b, k) for k in (*IDENTITY, *fields))
    )


def semantic(event: Event) -> dict[str, object]:
    return event.model_dump(exclude={"event_id"})


class Graph:
    """业务 ID 去重；同 ID 的冲突不通过时间排序择一取胜。"""

    def __init__(self, events: Sequence[Event]) -> None:
        self.tables = defaultdict(dict)
        self.ids = defaultdict(set)
        self.legacy_claims = defaultdict(set)
        self.children = defaultdict(set)
        self.parent_evidence = defaultdict(list)
        self.completed = {}
        for event in events:
            if event.event_type == "response_recorded":
                self.legacy_claims[event.legacy_call].add(event.response_id)
            family = next((f for f in KINDS if event.event_type.startswith(f + "_")), None)
            if family is None:
                continue
            identity = getattr(event, KINDS[family])
            parent_field = {
                "content_attempt": "generation_id",
                "logical_call": "content_attempt_id",
                "response": "logical_call_id",
            }.get(family)
            if parent_field:
                parent = getattr(event, parent_field)
                parent_kind = {
                    "content_attempt": "generation",
                    "logical_call": "content_attempt",
                    "response": "logical_call",
                }[family]
                self.children[(family, parent)].add(identity)
                self.parent_evidence[parent_kind, parent].append(event)
                self.ids[parent_kind].add(parent)
            self.ids[family].add(identity)
            table = self.tables[event.event_type]
            if identity not in table:
                table[identity] = event
            elif table[identity] is not None and semantic(table[identity]) != semantic(event):
                table[identity] = None

    def pair(
        self, family: str, identity: str, fields: tuple[str, ...] = ()
    ) -> tuple[Event | None, Event | None]:
        a = self.tables[family + "_started"].get(identity)
        b = self.tables[family + "_finished"].get(identity)
        return (a, b) if same(a, b, fields) else (None, None)

    def generation_pair(self, identity: str) -> tuple[Event | None, Event | None]:
        a, b = self.pair("generation", identity, UNIT)
        if a is None:
            return None, None
        bs, bf = self.pair("batch", a.batch_id)
        return (
            (a, b) if same(a, bs) and bf is not None and a.trigger == bs.trigger else (None, None)
        )

    def attempt_pair(self, identity: str) -> tuple[Event | None, Event | None]:
        a, b = self.pair("content_attempt", identity, ATTEMPT)
        if a is None:
            return None, None
        gs, gf = self.generation_pair(a.generation_id)
        return (a, b) if same(a, gs, UNIT) and gf is not None else (None, None)

    def call_pair(self, identity: str) -> tuple[Event | None, Event | None]:
        a, b = self.pair("logical_call", identity, ("content_attempt_id", "started_at"))
        if a is None:
            return None, None
        at, _ = self.attempt_pair(a.content_attempt_id)
        if not same(a, at):
            return None, None
        responses = [
            self.tables["response_recorded"].get(i) for i in self.children[("response", identity)]
        ]
        if any(r is None for r in responses):
            return None, None
        if b.outcome == "returned":
            if len(responses) != 1 or not same(a, responses[0], ("content_attempt_id",)):
                return None, None
            response = responses[0]
            if (
                len(self.legacy_claims[response.legacy_call]) != 1
                or response.model != at.model
                or not response.legacy_call.startswith(at.unit_key.replace("/", "__") + ".")
            ):
                return None, None
        elif responses:
            return None, None
        return a, b

    def generation(self, identity: str) -> tuple[Event, list[Event]] | None:
        if identity not in self.completed:
            self.completed[identity] = self._generation(identity)
        return self.completed[identity]

    def _generation(self, identity: str) -> tuple[Event, list[Event]] | None:
        a, b = self.generation_pair(identity)
        if a is None:
            return None
        attempts = self.children[("content_attempt", identity)]
        paired = [self.attempt_pair(i) for i in attempts]
        if any(start is None or not same(a, start, UNIT) for start, _ in paired):
            return None
        ends = sorted((end for _, end in paired), key=lambda e: e.attempt_index)
        if (
            [e.attempt_index for e in ends] != list(range(1, len(ends) + 1))
            or b.content_attempts_started != len(ends)
            or b.content_attempts_finished != len(ends)
            or (
                b.selected_content_attempt_id is not None
                and b.selected_content_attempt_id not in attempts
            )
        ):
            return None
        for end in ends:
            calls = self.children[("logical_call", end.content_attempt_id)]
            if len(calls) > 1 or (end.outcome == "checked" and not calls):
                return None
            for call_id in calls:
                _, finish = self.call_pair(call_id)
                if finish is None or (end.outcome == "checked" and finish.outcome != "returned"):
                    return None
        if b.repair_finished and (not ends or any(e.outcome != "checked" for e in ends)):
            return None
        return b, ends


@dataclass(frozen=True)
class Response:
    node: str
    model: str
    origin: str
    input_tokens: int | None
    output_tokens: int | None
    cost: float | None
    milliseconds: float | None
    date: str | None


def day(timestamp: str) -> str | None:
    try:
        return datetime.fromisoformat(timestamp).astimezone(BEIJING).date().isoformat()
    except OverflowError:
        return None


def _public_model(name: str) -> str:
    return "unknown" if name.lower().startswith(CREDENTIAL_PREFIXES) else name


def _response_rows(capture: CapturedProject, graph: Graph) -> tuple[list[Response], int, int]:
    calls = {r.name: r for r in capture.legacy if r.kind == "call"}
    responses = graph.tables["response_recorded"]
    claims = defaultdict(set)
    # 连冲突与模拟响应的显式旧引用也要保留，不能退回旧文件再计一笔。
    for e in capture.events:
        if e.event_type == "response_recorded":
            claims[e.legacy_call].add(e.response_id)
    call_claims = defaultdict(set)
    for e in capture.events:
        if e.event_type == "response_recorded":
            call_claims[e.logical_call_id].add(e.response_id)
    rows, invalid, simulated = [], 0, 0
    for response in responses.values():
        if response is None:
            invalid += 1
            continue
        if (
            len(claims[response.legacy_call]) != 1
            or len(call_claims[response.logical_call_id]) != 1
        ):
            invalid += 1
            continue
        if response.source == "fixture" or response.execution_mode == "simulated":
            simulated += 1
            continue
        call = calls.get(response.legacy_call)
        attempt = graph.tables["content_attempt_started"].get(response.content_attempt_id)
        finish = graph.tables["logical_call_finished"].get(response.logical_call_id)
        if finish is not None and (
            finish.outcome != "returned" or not same(response, finish, ("content_attempt_id",))
        ):
            invalid += 1
            continue
        # 旧 call 不存批次；只使用显式标识取响应耗时，不从模型名猜关系。
        if attempt is not None and (
            not same(response, attempt)
            or not response.legacy_call.startswith(attempt.unit_key.replace("/", "__") + ".")
        ):
            invalid += 1
            continue
        node = attempt.node if same(response, attempt) else response.legacy_call[:2]
        origin = "real" if response.execution_mode == "real" else "unknown"
        cost = response.estimated_cost
        if cost is not None:
            price = response.price_snapshot
            expected = (
                response.input_tokens * price.input_per_million
                + response.output_tokens * price.output_per_million
            ) / 1_000_000
            if not math.isclose(cost, expected, rel_tol=1e-9, abs_tol=1e-12):
                cost = None
        rows.append(
            Response(
                node,
                _public_model(response.model),
                origin,
                response.input_tokens,
                response.output_tokens,
                cost,
                call.seconds * 1000 if call and call.seconds is not None else None,
                day(response.occurred_at),
            )
        )
    for name, call in calls.items():
        if name in claims:
            continue
        if call.simulated:
            simulated += 1
            continue
        rows.append(
            Response(
                call.node,
                _public_model(call.model),
                "legacy_unknown",
                call.input_tokens,
                call.output_tokens,
                call.cost,
                call.seconds * 1000 if call.seconds is not None else None,
                None,
            )
        )
    return rows, invalid, simulated


def response_metrics(
    rows: Sequence[Response], *, base="ok", missing: int | None = 0, source="新观察"
) -> dict[str, Metric]:
    results = {"responses": metric(len(rows), len(rows), missing, base=base, source=source)}
    for key, attr, unit in [
        ("input_tokens", "input_tokens", "token"),
        ("output_tokens", "output_tokens", "token"),
        ("estimated_cost", "cost", "元"),
        ("response_ms", "milliseconds", "毫秒"),
    ]:
        values = [getattr(row, attr) for row in rows if getattr(row, attr) is not None]
        unknown = None if missing is None else len(rows) - len(values) + missing
        mean = key == "response_ms"
        results[key] = metric(
            sum(values),
            len(values),
            unknown,
            denominator=len(values) if mean else len(rows),
            calculation="mean" if mean else "sum",
            unit=unit,
            base=base,
            source=source,
            note="已返回响应耗时，不含失败请求和退避。"
            if mean
            else "已记录估算，旧估算/来源未知单列；失败未返回的费用未知，不代表供应商实扣。"
            if key == "estimated_cost"
            else "仅累计已知用量，旧零用量为未知；覆盖按输入和输出分别计算。",
        )
    return results


def _response_source(rows: Sequence[Response]) -> str:
    if not rows:
        return HISTORICAL
    legacy_count = sum(r.origin == "legacy_unknown" for r in rows)
    if legacy_count == len(rows):
        return LEGACY_CALL
    return HISTORICAL if legacy_count else "新观察"


def _scope_responses(
    rows: Sequence[Response],
    *,
    period: str,
    missing: int | None,
    base: str = "ok",
    source: str = "新观察",
) -> dict[str, Metric]:
    """输入只含所选日期和日期未知的响应，各指标分别保留实际数值缺口。"""
    if period == "all":
        return response_metrics(rows, base=base, missing=missing, source=source)
    dated = [r for r in rows if r.date is not None]
    undated = len(rows) - len(dated)
    metrics = response_metrics(
        dated, base=base, missing=None if missing is None else missing + undated, source=source
    )
    if undated:
        for key, item in metrics.items():
            metrics[key] = replace(
                item, state="partial", note=item.note + "日期未知的响应单列，未进入所选时段。"
            )
    return metrics


def _dated_bucket(
    rows: Sequence[Response], covered: bool, missing_state: State = "unknown"
) -> dict[str, Metric]:
    if missing_state in {"unavailable", "unrecorded"}:
        return {
            key: replace(item, unknown_count=None, denominator=None)
            for key, item in response_metrics([], base=missing_state).items()
        }
    metrics = response_metrics(rows, missing=0 if covered else None)
    if covered and not rows:
        _set_empty_sums(metrics)
    return metrics


def _set_empty_sums(metrics: dict[str, Metric]) -> None:
    for key, item in metrics.items():
        if item.calculation == "sum":
            metrics[key] = replace(
                item, value=0, numerator=0, denominator=None, unknown_count=0, state="ok"
            )


def _trend_days(now: datetime) -> tuple[str, ...]:
    today = now.astimezone(BEIJING).date()
    return tuple((today - timedelta(days=i)).isoformat() for i in reversed(range(7)))


def _trend(
    rows: Sequence[Response],
    production: Sequence[Event],
    gap_dates: set[str],
    unattributed_gap: bool,
    unavailable: bool,
    recent_days: tuple[str, ...],
) -> tuple[dict[str, dict[str, Metric]], dict[str, int], tuple[str, str] | None]:
    dates = {d for e in production if (d := day(e.occurred_at)) is not None}
    bounds = (min(dates), max(dates)) if dates and not unattributed_gap else None
    by_day = defaultdict(list)
    for row in rows:
        if row.date is not None:
            by_day[row.date].append(row)
    days = by_day.keys() | gap_dates | set(recent_days)
    trend, unknown = {}, {}
    missing_state = (
        "unavailable"
        if unavailable
        else "unrecorded"
        if not production and not unattributed_gap
        else "unknown"
    )
    for date in sorted(days):
        covered = bounds is not None and bounds[0] <= date <= bounds[1] and date not in gap_dates
        trend[date] = _dated_bucket(by_day[date], covered, missing_state)
        unknown[date] = int(not covered)
    return trend, unknown, bounds


def _in_period(timestamp: str, period: str, now: datetime) -> bool:
    if period == "all":
        return True
    today = now.astimezone(BEIJING).date()
    start = today - timedelta(days=(7 if period == "last7Days" else 30) - 1)
    local_day = day(timestamp)
    return local_day is not None and start.isoformat() <= local_day <= today.isoformat()


def _generation_metrics(
    graph: Graph, eligible: Callable[[Event], bool], base: str, gap: bool, node: str | None = None
) -> dict[str, Metric]:
    saved, repaired, unknown, unknown_n5 = [], [], 0, 0
    for identity in graph.ids["generation"]:
        raw = graph.tables["generation_finished"].get(identity) or graph.tables[
            "generation_started"
        ].get(identity)
        if raw is None:
            evidence = graph.parent_evidence["generation", identity]
            if evidence and not any(eligible(e) and node in (None, e.node) for e in evidence):
                continue
            unknown += 1
            unknown_n5 += not evidence or any(e.node == "n5" for e in evidence)
            continue
        if node is not None and raw.node != node:
            continue
        if not eligible(raw):
            continue
        result = graph.generation(identity)
        if result is None:
            unknown += 1
            unknown_n5 += raw.node == "n5"
        else:
            finish, attempts = result
            if finish.artifact_saved:
                saved.append(finish)
            if finish.repair_finished:
                repaired.append((finish, attempts))
    unknown = None if gap else unknown
    count = len(repaired)
    retries = sum(len(attempts) - 1 for _, attempts in repaired)
    retried = sum(len(attempts) > 1 for _, attempts in repaired)
    first = sum(
        len(attempts) == 1
        and attempts[0].hard_issue_count == 0
        and attempts[0].soft_issue_count == 0
        and not finish.exhausted
        for finish, attempts in repaired
    )
    results = {}
    for key, total, calculation in [
        ("content_retries", retries, "sum"),
        ("content_retry_rate", retried, "ratio"),
        ("first_pass_rate", first, "ratio"),
    ]:
        results[key] = metric(
            total,
            count,
            unknown,
            denominator=count,
            calculation=calculation,
            unit="比例" if calculation == "ratio" else "次",
            base=base,
            note="程序修补后的完整修复记录；不代表艺术质量，也不证明产物已保存。",
        )
    results["generation_ms"] = metric(
        sum(e.elapsed_ms for e in saved),
        len(saved),
        unknown,
        denominator=len(saved),
        calculation="mean",
        unit="毫秒",
        base=base,
        note="完整成功生成的单调耗时；并发单元时长不是墙钟总时长。",
    )
    shots = [e for e in saved if e.node == "n5" and e.output_shot_count is not None]
    shot_unknown = (
        None
        if unknown is None
        else unknown_n5 + sum(e.node == "n5" and e.output_shot_count is None for e in saved)
    )
    for key, calculation in [("fallback_shots", "sum"), ("fallback_shot_rate", "ratio")]:
        results[key] = metric(
            sum(e.fallback_shot_count for e in shots),
            len(shots),
            shot_unknown,
            denominator=sum(e.output_shot_count for e in shots),
            calculation=calculation,
            unit="比例" if calculation == "ratio" else "镜头",
            base=base,
            note="成功保存时的历史保底，重生成另计；不是当前存量。",
        )
    results["fallback_generation_rate"] = metric(
        sum(e.fallback_unit_count for e in saved),
        len(saved),
        unknown,
        denominator=len(saved),
        calculation="ratio",
        unit="比例",
        base=base,
    )
    return results


def _network_metrics(
    graph: Graph, eligible: Callable[[Event], bool], base: str, gap: bool
) -> dict[str, Metric]:
    known, unknown = [], 0
    for identity in graph.ids["logical_call"]:
        raw = graph.tables["logical_call_finished"].get(identity) or graph.tables[
            "logical_call_started"
        ].get(identity)
        if raw is not None and not eligible(raw):
            continue
        evidence = graph.parent_evidence["logical_call", identity]
        if raw is None and evidence and not any(eligible(e) for e in evidence):
            continue
        start, finish = graph.call_pair(identity)
        if start is not None:
            attempt = graph.tables["content_attempt_started"][start.content_attempt_id]
            if graph.generation(attempt.generation_id) is None:
                finish = None
        if finish is None:
            unknown += 1
        elif finish.request_count:
            known.append(finish)
    unknown = None if gap else unknown
    results = {}
    for key, total, calculation, unit in [
        ("network_retries", sum(e.network_retry_count for e in known), "sum", "次"),
        ("network_retry_rate", sum(e.network_retry_count > 0 for e in known), "ratio", "比例"),
        ("logical_ms", sum(e.elapsed_ms for e in known), "mean", "毫秒"),
    ]:
        results[key] = metric(
            total,
            len(known),
            unknown,
            denominator=len(known),
            calculation=calculation,
            unit=unit,
            base=base,
            note="逻辑调用汇总含最终失败与退避，零请求排除；不能逐次诊断。",
        )
    return results


def _author_metrics(
    graph: Graph, eligible: Callable[[Event], bool], base: str, gap: bool
) -> dict[str, Metric]:
    finished, unknown = [], 0
    unknown_actions = defaultdict(int)
    for identity in graph.ids["author_operation"]:
        raw = graph.tables["author_operation_finished"].get(identity) or graph.tables[
            "author_operation_started"
        ].get(identity)
        if raw is not None and not eligible(raw):
            continue
        start, end = graph.pair("author_operation", identity, AUTHOR)
        if start is None:
            unknown += 1
            unknown_actions[raw.action if raw is not None else "unknown"] += 1
        else:
            finished.append(end)
    results = {}
    uncertain = None if gap else unknown
    for name, action in [
        ("saves", "save"),
        ("handles", "handle"),
        ("deletes", "delete"),
        ("approvals", "approve"),
        ("reopens", "reopen"),
    ]:
        relevant = [e for e in finished if e.action == action]
        count = sum(
            e.outcome == "committed" and (e.has_content_change or action != "save")
            for e in relevant
        )
        action_unknown = None if gap else unknown_actions[action] + unknown_actions["unknown"]
        results["author_" + name] = metric(
            count,
            len(relevant),
            action_unknown,
            base=base,
            note="仅为已记录的操作；对象无法识别时整个操作无记录。保存只计成功且内容有变化，其他动作分列。",
        )
    results["author_rejected"] = metric(
        sum(e.outcome == "failed" for e in finished),
        len(finished),
        uncertain,
        base=base,
        note="未保存/被拒绝：常见原因是业务校验拒绝，不能称为保存出错。",
    )
    results["author_unknown"] = metric(
        unknown,
        len(finished) + unknown,
        None if gap else 0,
        base=base,
        note="仅有一端或归属冲突的操作为结果未知，不计成功或失败。",
    )
    return results


def _legacy_metrics(
    capture: CapturedProject, rows: Sequence[Response], missing: int
) -> dict[str, Metric]:
    base = "ok" if capture.legacy else "unrecorded"
    results = response_metrics(
        [r for r in rows if r.origin == "legacy_unknown"],
        base=base,
        missing=missing,
        source="旧记录，来源与日期未知",
    )
    simulated_units = {r.unit for r in capture.legacy if r.simulated}
    simulated_units.update(
        e.unit_key
        for e in capture.events
        if e.event_type.startswith("content_attempt_") and e.source == "fixture"
    )
    simulated_attempts = {
        e.content_attempt_id
        for e in capture.events
        if e.event_type == "response_recorded" and e.execution_mode == "simulated"
    }
    simulated_units.update(
        e.unit_key
        for e in capture.events
        if e.event_type.startswith("content_attempt_")
        and e.content_attempt_id in simulated_attempts
    )
    summaries = [
        r
        for r in capture.legacy
        if r.kind == "summary" and r.attempts and r.unit not in simulated_units
    ]
    # 不按 call 序列分组，也不把响应数量减摘要数量当缺失生成数量。
    unknown = None if missing or any(r.kind == "call" for r in capture.legacy) else 0
    for key, total, calc in [
        ("content_retries", sum(r.attempts - 1 for r in summaries), "sum"),
        ("content_retry_rate", sum(r.attempts > 1 for r in summaries), "ratio"),
        ("first_pass_rate", sum(r.first_pass for r in summaries), "ratio"),
    ]:
        results[key] = metric(
            total,
            len(summaries),
            unknown,
            denominator=len(summaries),
            calculation=calc,
            unit="比例" if calc == "ratio" else "次",
            base=base,
            source="旧摘要，日期未知",
            note="旧摘要与新生成关系未知，分区列示且不相加；缺摘要不推通过或生成次数。程序修补后口径。",
        )
    return results


def summarize(
    capture: CapturedProject, *, period: str = "all", now: datetime | None = None
) -> ProjectReport:
    if period not in {"all", "last7Days", "last30Days"}:
        raise ValueError("不支持的内部统计时段")
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("统计时间必须带时区")
    events, invalid = [], capture.invalid_records
    for event in capture.events:
        try:
            parsed = parse_event(event)
            if parsed.project_id != capture.project_id:
                raise ValueError("不匹配的作品")
            events.append(parsed)
        except ValueError:
            invalid += 1
    capture = replace(capture, events=tuple(events))
    full_graph = Graph(events)
    rows, conflicts, simulated = _response_rows(capture, full_graph)
    # 明确模拟响应所属生成不进入生产修复/网络统计；fixture 整个会话隔离。
    simulated_attempts = {
        e.content_attempt_id
        for e in events
        if e.event_type == "response_recorded" and e.execution_mode == "simulated"
    }
    simulated_gens = {
        e.generation_id
        for e in events
        if e.event_type.startswith("content_attempt_")
        and e.content_attempt_id in simulated_attempts
    }
    simulated_calls = {
        e.logical_call_id
        for e in events
        if e.event_type == "response_recorded" and e.execution_mode == "simulated"
    }
    production = [
        e
        for e in events
        if e.source == "desktop"
        and getattr(e, "generation_id", None) not in simulated_gens
        and getattr(e, "content_attempt_id", None) not in simulated_attempts
        and getattr(e, "logical_call_id", None) not in simulated_calls
    ]
    graph = Graph(production)
    # 来源隔离不能把跨来源的同 ID 冲突洗成一条完整生产链。
    graph.legacy_claims = full_graph.legacy_claims
    for kind, table in graph.tables.items():
        for identity in table:
            if full_graph.tables[kind].get(identity) is None:
                table[identity] = None
    gap_count = sum(e.event_type == "recording_gap" for e in production)
    gap = bool(invalid or gap_count or capture.observation_state in {"partial", "unavailable"})
    base = capture.observation_state
    if base in {"partial", "empty"}:
        base = "ok"
    eligible = lambda event: _in_period(event.occurred_at, period, now)
    missing = None if gap else conflicts
    group_rows = [
        r
        for r in rows
        if period == "all" or r.date is None or _in_period(r.date + "T00:00:00+08:00", period, now)
    ]
    observations = [r for r in group_rows if r.origin != "legacy_unknown"]
    recorded = _scope_responses(observations, base=base, missing=missing, period=period)
    recorded.update(_generation_metrics(graph, eligible, base, gap))
    recorded.update(_network_metrics(graph, eligible, base, gap))
    legacy_invalid = sum(r.kind == "invalid" for r in capture.legacy)
    legacy = _legacy_metrics(capture, rows, legacy_invalid)
    history_base = "ok" if rows else base
    history_missing = None if gap or legacy_invalid else conflicts
    historical = response_metrics(
        rows, base=history_base, missing=history_missing, source=HISTORICAL
    )
    selected_responses = _scope_responses(
        group_rows,
        base=history_base,
        missing=history_missing,
        period=period,
        source=_response_source(group_rows),
    )
    undated_rows = [r for r in rows if r.date is None]
    undated_cost = response_metrics(
        undated_rows,
        base=history_base,
        missing=history_missing,
        source=_response_source(undated_rows),
    )["estimated_cost"]
    if not undated_rows and history_base == "ok" and history_missing == 0:
        undated_cost = replace(undated_cost, value=0, numerator=0, denominator=None, state="ok")
    groups = {dimension: {} for dimension in ("node", "model", "origin")}
    for dimension, bucket in groups.items():
        for value in sorted({getattr(r, dimension) for r in group_rows}):
            members = [r for r in group_rows if getattr(r, dimension) == value]
            bucket[value] = _scope_responses(
                members,
                missing=history_missing,
                period=period,
                source=_response_source(members),
            )
    for node in sorted({e.node for e in production if hasattr(e, "node")}):
        groups["node"].setdefault(node, {}).update(
            _generation_metrics(graph, eligible, base, gap, node)
        )
    gap_dates = {day(e.occurred_at) for e in production if e.event_type == "recording_gap"}
    uncertain_dates = bool(
        invalid
        or legacy_invalid
        or conflicts
        or None in gap_dates
        or capture.state == "unavailable"
        or base == "unavailable"
        or (capture.observation_state == "partial" and not gap_dates)
        or any(r.date is None for r in observations)
    )
    recent_days = _trend_days(now)
    scoped_gaps = {
        d for d in gap_dates if d is not None and _in_period(d + "T00:00:00+08:00", period, now)
    }
    trend, trend_unknown, bounds = _trend(
        [r for r in group_rows if r.date is not None],
        production,
        scoped_gaps,
        uncertain_dates,
        capture.state == "unavailable" or base == "unavailable",
        recent_days,
    )
    covered_window = False
    if period != "all" and bounds and not scoped_gaps and not undated_rows:
        days = 7 if period == "last7Days" else 30
        start = (now.astimezone(BEIJING).date() - timedelta(days=days - 1)).isoformat()
        covered_window = bounds[0] <= start and recent_days[-1] <= bounds[1]
    if covered_window and not group_rows:
        _set_empty_sums(selected_responses)
    author_metrics = _author_metrics(graph, eligible, base, gap and not covered_window)
    saves = author_metrics["author_saves"]
    if covered_window and saves.state == "empty" and saves.unknown_count == 0:
        author_metrics["author_saves"] = replace(saves, value=0, numerator=0, state="ok")
    recorded.update(author_metrics)
    coverage = Coverage(
        unavailable_projects=int(capture.state == "unavailable"),
        invalid_records=invalid + legacy_invalid + conflicts,
        gap_events=gap_count,
        simulated_responses=simulated,
        unknown_source_responses=sum(r.origin != "real" for r in rows),
        undated_responses=sum(r.date is None for r in rows),
        dated_responses=sum(r.date is not None for r in rows),
        earliest_visible_at=min(
            (e.occurred_at for e in production), key=datetime.fromisoformat, default=None
        ),
        latest_visible_at=max(
            (e.occurred_at for e in production), key=datetime.fromisoformat, default=None
        ),
    )
    if capture.is_example:
        for mapping in (historical, recorded, legacy, selected_responses):
            for key, value in mapping.items():
                mapping[key] = replace(
                    value,
                    source="内置示例",
                    note="示例未记录历史；只显示当前快照，不进入全部作品汇总。",
                )
    state = capture.state
    if state == "unavailable":
        for mapping in (historical, recorded, legacy, selected_responses):
            for key, value in mapping.items():
                mapping[key] = replace(
                    value,
                    value=None,
                    numerator=None,
                    known_count=0,
                    unknown_count=None,
                    state="unavailable",
                )
        undated_cost = replace(
            undated_cost, value=None, numerator=None, state="unavailable", unknown_count=None
        )
    elif (
        gap
        or legacy_invalid
        or any(
            m.state in {"partial", "unknown"}
            for m in (
                *recorded.values(),
                *historical.values(),
                *legacy.values(),
                *capture.current.values(),
                *selected_responses.values(),
            )
        )
    ):
        state = "partial"
    return ProjectReport(
        capture.project_id,
        historical,
        recorded,
        legacy,
        capture.current,
        groups,
        trend,
        coverage,
        state,
        capture.reason,
        capture.captured_at,
        capture.is_example,
        selected_responses=selected_responses,
        undated_cost=undated_cost,
        trend_unknown_projects=trend_unknown,
        trend_recording_range=bounds,
        trend_days=recent_days,
    )


def merge_metrics(items: Sequence[Metric]) -> Metric:
    """合并原始分子/分母；不同维度的缺失不能猜作同一种样本。"""
    if not items:
        return Metric()
    first = next((m for m in items if m.state not in {"unavailable", "unrecorded"}), items[0])
    known = sum(m.known_count for m in items)
    unknown = (
        None
        if any(m.unknown_count is None or m.state in {"unavailable", "unrecorded"} for m in items)
        else sum(m.unknown_count for m in items)
    )
    total = sum(m.numerator or 0 for m in items)
    denominator = (
        None
        if all(m.denominator is None for m in items)
        else sum(m.denominator or 0 for m in items)
    )
    result = metric(
        total,
        known,
        unknown,
        denominator=denominator,
        calculation=first.calculation,
        unit=first.unit,
        base=first.state,
        note=first.note,
        source=first.source,
    )
    if first.calculation == "sum" and any(m.value is not None for m in items):
        result = replace(
            result,
            value=total,
            numerator=total,
            denominator=None
            if denominator == 0 and any(m.value == 0 and m.denominator is None for m in items)
            else denominator,
            state="partial" if unknown is None or unknown > 0 else "ok",
        )
    if all(m.state == "unavailable" for m in items):
        result = replace(result, state="unavailable")
    elif not known and all(m.state == "unrecorded" for m in items):
        result = replace(result, state="unrecorded")
    elif not known and any(m.state == "partial" for m in items):
        result = replace(result, state="partial")
    sources = {m.source for m in items if m.state not in {"unavailable", "unrecorded", "unknown"}}
    if len(sources) > 1 and sources <= {HISTORICAL, LEGACY_CALL, "新观察"}:
        result = replace(result, source=HISTORICAL)
    return result


def aggregate(reports: tuple[ProjectReport, ...], *, now: datetime | None = None) -> ProjectReport:
    reports = tuple(r for r in reports if not r.is_example)
    if not reports:
        empty = summarize(CapturedProject("aggregate"), now=now)
        return replace(
            empty,
            coverage=Coverage(project_count=0),
            trend_unknown_projects=dict.fromkeys(empty.trend, 0),
        )
    sections = {}
    for section in ("historical", "recorded", "legacy", "current", "selected_responses"):
        keys = set().union(*(getattr(r, section).keys() for r in reports))
        sections[section] = {
            key: merge_metrics(
                [
                    getattr(r, section).get(
                        key,
                        Metric(state="unavailable" if r.state == "unavailable" else "unrecorded"),
                    )
                    for r in reports
                ]
            )
            for key in sorted(keys)
        }
    groups = {}
    for dimension in ("node", "model", "origin"):
        groups[dimension] = {}
        for value in set().union(*(r.groups.get(dimension, {}).keys() for r in reports)):
            mappings = [
                r.groups[dimension][value] for r in reports if value in r.groups.get(dimension, {})
            ]
            groups[dimension][value] = {
                key: merge_metrics(
                    [m[key] for m in mappings if key in m]
                    + [
                        Metric(state="unknown")
                        for r in reports
                        if key not in r.groups.get(dimension, {}).get(value, {})
                        and (
                            r.state == "unavailable"
                            or r.coverage.invalid_records
                            or r.coverage.gap_events
                        )
                    ]
                )
                for key in set().union(*(m.keys() for m in mappings))
            }
    trend, trend_unknown = {}, {}
    for date in sorted(set().union(*(r.trend.keys() for r in reports))):
        maps, unknown = [], 0
        for report in reports:
            if date in report.trend:
                maps.append(report.trend[date])
                unknown += report.trend_unknown_projects[date]
            else:
                bounds = report.trend_recording_range
                covered = bounds is not None and bounds[0] <= date <= bounds[1]
                missing_state = "unknown"
                if report.state == "unavailable":
                    missing_state = "unavailable"
                elif (
                    report.coverage.earliest_visible_at is None
                    and not report.coverage.invalid_records
                ):
                    missing_state = "unrecorded"
                maps.append(_dated_bucket([], covered, missing_state))
                unknown += int(not covered)
        trend[date] = {key: merge_metrics([m[key] for m in maps]) for key in maps[0]}
        trend_unknown[date] = unknown
    counts = {
        key: sum(getattr(r.coverage, key) for r in reports)
        for key in (
            "project_count",
            "unavailable_projects",
            "invalid_records",
            "gap_events",
            "simulated_responses",
            "unknown_source_responses",
            "undated_responses",
            "dated_responses",
        )
    }
    times = [r.coverage.earliest_visible_at for r in reports if r.coverage.earliest_visible_at]
    ends = [r.coverage.latest_visible_at for r in reports if r.coverage.latest_visible_at]
    coverage = Coverage(
        **counts,
        earliest_visible_at=min(times, key=datetime.fromisoformat, default=None),
        latest_visible_at=max(ends, key=datetime.fromisoformat, default=None),
    )
    state = (
        "unavailable"
        if coverage.unavailable_projects == len(reports)
        else "partial"
        if any(r.state != "ok" for r in reports)
        else "ok"
    )
    reasons = {r.reason for r in reports}
    return ProjectReport(
        "aggregate",
        **sections,
        groups=groups,
        trend=trend,
        coverage=coverage,
        state=state,
        reason=next(iter(reasons)) if state == "unavailable" and len(reasons) == 1 else None,
        undated_cost=merge_metrics([r.undated_cost for r in reports]),
        trend_unknown_projects=trend_unknown,
        trend_days=_trend_days(now) if now is not None else reports[0].trend_days,
    )
