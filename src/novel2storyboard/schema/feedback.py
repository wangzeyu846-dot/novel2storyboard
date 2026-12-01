"""把问题列表整理成给大模型看的中文反馈。"""

from collections.abc import Sequence

from novel2storyboard.schema.common import ValidationIssue


def format_issues(issues: Sequence[ValidationIssue], limit: int = 20) -> str:
    """每条问题一行；超过 limit 条时只列前 limit 条，并说明还剩多少。

    限制条数是因为：几十个镜头各有两处错时会有上百条问题，全部发给模型既费钱，效果也不好。
    """
    lines = [f"- {issue.where or '整体'}：{issue.message}" for issue in issues[:limit]]
    if len(issues) > limit:
        lines.append(f"……另有 {len(issues) - limit} 条问题没有列出，请一并检查同类问题")
    return "\n".join(lines)
