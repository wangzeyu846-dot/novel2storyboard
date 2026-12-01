"""将作品统计和校准快照投影为只读合同。百分比用 0～100，均分保留原评分量纲。"""

from pydantic.alias_generators import to_camel

from novel2storyboard.server import dashboard_contracts as dt
from novel2storyboard.server.dashboard_evaluation import (
    TOO_LARGE_MESSAGE,
    EvaluationGroup,
    EvaluationMetric,
    EvaluationRead,
)
from novel2storyboard.server.dashboard_models import AllReports, Metric, ProjectReport

LABELS = {
    "responses": "已记录模型响应",
    "input_tokens": "已记录输入 token",
    "output_tokens": "已记录输出 token",
    "estimated_cost": "已记录估算费用",
    "response_ms": "已返回响应平均耗时",
    "generation_ms": "已记录完整生成耗时",
    "content_retries": "内容重试次数",
    "content_retry_rate": "内容重试发生率",
    "first_pass_rate": "修复记录一次通过率",
    "network_retries": "网络重试次数",
    "network_retry_rate": "网络重试发生率",
    "logical_ms": "逻辑调用平均耗时",
    "fallback_shots": "实际保底镜头数",
    "fallback_shot_rate": "实际保底镜头比例",
    "fallback_generation_rate": "发生保底的生成比例",
    "planned_episodes": "计划集数",
    "generated_episodes": "已生成可读集数",
    "ungenerated_episodes": "未生成集数",
    "unknown_episodes": "状态未知集数",
    "approved_episodes": "有效已确认集数",
    "approval_rate": "当前有效审核进度",
    "needs_human": "当前待人工处理镜头",
    "needs_human_rate": "当前待人工处理镜头占比",
    "omitted_episodes": "示例未收录集数",
    "author_saves": "已记录作者内容保存",
    "author_handles": "已记录处理",
    "author_deletes": "已记录删除",
    "author_approvals": "已记录审核确认",
    "author_reopens": "已记录撤回确认",
    "author_rejected": "未保存或被拒绝的操作",
    "author_unknown": "结果未知的作者操作",
    "paragraph_coverage": "原文段落覆盖率",
    "quote_found_ratio": "摘录原文可核验比例",
    "inferred_ratio": "推断标注比例",
    "episode_chars_in_target": "分集原文字数达标率",
    "core_points_dropped": "被删除的核心情节点个数",
    "verbatim_line_ratio": "台词原话比例",
    "dialogue_chars_in_target": "剧本台词字数达标率",
    "duration_in_target": "分镜时长达标率",
    "shots_in_target": "镜头数达标率",
    "padded_shot_ratio": "程序补齐时长的镜头比例",
    "generation_retry_rate": "生成内容重试率",
    "generation_first_pass_rate": "生成一次通过率",
    "accuracy": "情节点准确",
    "completeness": "情节点完整",
    "basis_honesty": "依据标注诚实",
    "selection": "取舍合理",
    "hook_concrete": "钩子具体",
    "hook_boundary": "钩子不越界",
    "synopsis_facts": "梗概无新增事实",
    "faithful": "忠于原文",
    "playable": "可演性",
    "narration": "旁白使用正确",
    "one_beat": "一个镜头一个信息点",
    "drawable": "画面可画",
}
_UNITS = {
    "次": "count",
    "元": "yuan",
    "token": "token",
    "毫秒": "ms",
    "比例": "percent",
    "集": "episode",
    "镜头": "shot",
}
_SOURCES = {
    "新观察": "recorded",
    "已记录集合": "recorded",
    "旧记录，来源与日期未知": "legacyCall",
    "旧摘要，日期未知": "legacySummary",
    "历史累计：新记录与来源未知旧记录，显式关联去重": "history",
    "本次只读作品快照": "current",
    "内置示例": "example",
}
_MESSAGES = {
    "busy": "作品正在生成或保存，请稍后刷新",
    "not_found": "作品不存在或已从书架移除。",
    "unreadable": "作品数据损坏或暂时无法读取。",
    "unsafe": "作品文件不符合安全读取条件。",
    "changed": "数据在读取期间发生变化，请刷新。",
    "too_large": TOO_LARGE_MESSAGE,
    "invalid_index": "书架索引损坏，无法确认作品范围。",
    "recovery_required": "作品数据等待恢复，请稍后刷新。",
    "evaluation_unavailable": "评测数据不可用，请检查随附资源。",
}


def _metric(key: str, m: Metric) -> dt.DashboardMetric:
    value = m.value
    if m.denominator == 0:
        value = None
    elif m.calculation == "ratio" and value is not None:
        value *= 100
    return dt.DashboardMetric(
        key=key,
        label=LABELS[key],
        state=m.state,
        source=_SOURCES[m.source],
        unit=_UNITS[m.unit],
        numerator=m.numerator,
        denominator=m.denominator,
        value=value,
        known_count=m.known_count,
        unknown_count=m.unknown_count,
        note=m.note,
    )


def _metrics(items: dict[str, Metric]) -> list[dt.DashboardMetric]:
    return [_metric(k, m) for k, m in sorted(items.items())]


def _current(report: ProjectReport) -> list[dt.DashboardMetric]:
    if report.state != "unavailable" or report.current:
        return _metrics(report.current)
    # 作品被锁定或捕获失败时，卡片仍有状态、单位和可展示的原因。
    units = {
        "planned_episodes": "集",
        "generated_episodes": "集",
        "ungenerated_episodes": "集",
        "unknown_episodes": "集",
        "approved_episodes": "集",
        "approval_rate": "比例",
        "needs_human": "镜头",
        "needs_human_rate": "比例",
    }
    if report.is_example:
        units["omitted_episodes"] = "集"
    return _metrics(
        {
            key: Metric(
                unit=unit,
                state="unavailable",
                source="本次只读作品快照",
                note=_MESSAGES.get(report.reason, "作品数据暂不可用。"),
            )
            for key, unit in units.items()
        }
    )


def _example(report: ProjectReport) -> dt.DashboardExample:
    return dt.DashboardExample(
        project_id=report.project_id,
        state=report.state,
        reason=report.reason,
        message=_MESSAGES.get(report.reason),
        current=_current(report),
    )


def _project_issue(report: ProjectReport, reason: str) -> dt.DashboardProjectIssue:
    return dt.DashboardProjectIssue(
        project_id=report.project_id,
        reason=reason,
        message=_MESSAGES[reason]
        if report.state == "unavailable"
        else "部分作品记录或剧集数据不可读，已统计其余可核验的数据。",
    )


def _trend(report: ProjectReport) -> list[dt.DashboardDay]:
    # 总量可覆盖全部历史，定稿中的日趋势窗口始终是北京时间的最近七个自然日。
    return [
        dt.DashboardDay(
            date=date,
            unknown_project_count=report.trend_unknown_projects[date],
            responses=_metric("responses", report.trend[date]["responses"]),
            estimated_cost=_metric("estimated_cost", report.trend[date]["estimated_cost"]),
        )
        for date in report.trend_days
    ]


def project_dashboard(report: ProjectReport | AllReports, period: str) -> dt.DashboardResponse:
    multi = isinstance(report, AllReports)
    row = report.aggregate if multi else report
    projects = report.projects if multi else (report,)
    cov = row.coverage
    # 索引都无法捕获时，作品数本身未知。单个失败或部分作品不可用时，已知的书架规模仍可报告。
    unread_shelf = multi and row.state == "unavailable" and not projects and row.reason is not None
    unavailable = [p for p in projects if p.state == "unavailable"]
    partial = [
        p
        for p in projects
        if p.state != "unavailable"
        and (
            p.coverage.invalid_records
            or any(m.state in {"partial", "unknown"} for m in p.current.values())
        )
    ]
    incomplete = unread_shelf or bool(unavailable)
    coverage = dt.DashboardCoverage(
        project_count=None if unread_shelf else cov.project_count,
        unavailable_projects=None if unread_shelf else len(unavailable),
        available_projects=None if unread_shelf else cov.project_count - len(unavailable),
        invalid_records=None if incomplete else cov.invalid_records,
        gap_events=None if incomplete else cov.gap_events,
        simulated_responses=None if incomplete else cov.simulated_responses,
        unknown_source_responses=None if incomplete else cov.unknown_source_responses,
        dated_responses=None if incomplete else cov.dated_responses,
        earliest_visible_at=cov.earliest_visible_at,
        latest_visible_at=cov.latest_visible_at,
        complete_history=cov.complete_history,
        note=cov.note,
    )
    return dt.DashboardResponse(
        scope="all" if multi else "project",
        range=period,
        project_id=None if multi else row.project_id,
        is_example=row.is_example,
        captured_at=row.captured_at,
        recording_since=cov.earliest_visible_at,
        state=row.state,
        reason=row.reason,
        message=_MESSAGES.get(row.reason)
        or ("作品数据暂不可用，原因见作品清单。" if row.state == "unavailable" else None),
        coverage=coverage,
        date_unknown_count=None if incomplete or cov.invalid_records else cov.undated_responses,
        date_unknown_cost=_metric("estimated_cost", row.undated_cost),
        selected_responses=_metrics(row.selected_responses),
        historical=_metrics(row.historical),
        recorded=_metrics(row.recorded),
        legacy=_metrics(row.legacy),
        current=_current(row),
        groups=[
            dt.DashboardGroup(dimension=dim, name=name, metrics=_metrics(items))
            for dim, buckets in sorted(row.groups.items())
            for name, items in sorted(buckets.items())
        ],
        trend=_trend(row),
        unavailable_projects=[_project_issue(p, p.reason) for p in unavailable],
        partial_projects=[_project_issue(p, "unreadable") for p in partial],
        example=_example(report.example) if multi and report.example else None,
    )


def _evaluation_metrics(
    items: dict[str, EvaluationMetric],
    kind: str,
    group: EvaluationGroup,
) -> list[dt.DashboardMetric]:
    notes = {
        "judge": "有效评分之和除以本维度有效样本数。",
        "program": "原始整数分子除以该指标适用分母。",
        "exact": "分数完全相同的配对数除以有效配对数。",
        "within_one": "相差不超过 1 分的配对数除以有效配对数。",
    }
    metrics = []
    for key, m in items.items():
        known = m.denominator
        if kind == "program":
            # 程序指标的分母可以是镜头数，而覆盖数的单位是样本。
            known = (
                group.sample_count - m.excluded_count
                if group.sample_count is not None and m.excluded_count is not None
                else None
            )
        unit = "score" if kind == "judge" else "percent"
        note = notes[kind]
        if key == "core_points_dropped":
            unit, note = "count", "累计可核验的核心情节点删除个数。"
        value = None
        if m.denominator:
            value = m.numerator if unit == "count" else m.numerator / m.denominator
            if unit == "percent":
                value *= 100
        if m.reason:
            note += m.reason + "。"
        if m.denominator == 0 and m.state == "partial":
            note += "有效样本为 0，暂无可显示的值。"
        metrics.append(
            dt.DashboardMetric(
                key=key,
                label="忠于原文出处"
                if key == "faithful" and group.identity.node == "n5"
                else LABELS[key],
                state=m.state,
                numerator=m.numerator,
                denominator=m.denominator,
                value=value,
                unit=unit,
                source="evaluation",
                known_count=known,
                unknown_count=m.excluded_count,
                note=note,
            )
        )
    return metrics


def _evaluation_group(g: EvaluationGroup) -> dt.DashboardEvaluationGroup:
    return dt.DashboardEvaluationGroup(
        identity=dt.DashboardEvaluationIdentity.model_validate(g.identity.model_dump()),
        variant=g.variant,
        judge_node=g.judge_node,
        calibration_kind=g.calibration_kind,
        sample_count=g.sample_count,
        rubric_version_label=g.rubric_version_label,
        unknown_reasons={to_camel(k): v for k, v in g.unknown_reasons.items()},
        limitations=g.limitations,
        source_sha256s=g.source_sha256s,
        program=_evaluation_metrics(g.program, "program", g),
        judge=_evaluation_metrics(g.judge, "judge", g),
        exact=_evaluation_metrics(g.exact, "exact", g),
        within_one=_evaluation_metrics(g.within_one, "within_one", g),
    )


def evaluation_dashboard(read: EvaluationRead) -> dt.EvaluationDashboard:
    snapshot = read.snapshot
    if read.state == "unavailable" or snapshot is None:
        reason = "too_large" if read.reason == TOO_LARGE_MESSAGE else "evaluation_unavailable"
        return dt.EvaluationDashboard(
            state="unavailable",
            reason=reason,
            message=_MESSAGES[reason],
            schema_version=None,
            sources=[],
            groups=[],
        )
    return dt.EvaluationDashboard(
        state="ok",
        reason=None,
        message=None,
        schema_version=snapshot.schemaVersion,
        sources=[dt.DashboardEvaluationSource.model_validate(s) for s in snapshot.sources],
        groups=[_evaluation_group(g) for g in snapshot.groups],
    )
