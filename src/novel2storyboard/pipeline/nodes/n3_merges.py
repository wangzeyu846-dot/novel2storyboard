"""分集计划的程序修补：把合并链拉直（ADR-025，做法同 ADR-022）。

模型拆集时写过 P06-12→P06-11→P06-10→P06-09 这样的链：每一步都并进一个本身也被并掉的
情节点，规则要求合并目标必须是保留的情节点，整份计划因此不合格。意思是明确的（最终都并进
P06-09），由程序改成直接并进最终保留的那个。链的尽头不是保留的情节点、或者绕成了圈，
就不改，留给检查去报。只用到对象的字段，免得和 n3_plan 互相导入。
"""

from typing import Any


def _final_target(start: str, decisions: dict[str, Any]) -> str | None:
    seen = {start}
    target = decisions[start].merged_into
    while target in decisions and decisions[target].decision == "merge":
        if target in seen:
            return None
        seen.add(target)
        target = decisions[target].merged_into
    if target in decisions and decisions[target].decision == "keep":
        return target
    return None


def flatten_merges(plan: Any, ctx: Any) -> tuple[Any, list[str]]:
    decisions = {d.plot_point_id: d for d in plan.decisions}
    fixed, moved = [], []
    for d in plan.decisions:
        target = d.merged_into
        if d.decision == "merge" and target in decisions and decisions[target].decision == "merge":
            final = _final_target(d.plot_point_id, decisions)
            if final is not None:
                moved.append(f"{d.plot_point_id}→{final}")
                d = d.model_copy(update={"merged_into": final})
        fixed.append(d)
    if not moved:
        return plan, []
    note = f"程序把 {len(moved)} 个情节点的合并目标改成了最终保留的情节点（{'、'.join(moved)}）"
    return plan.model_copy(update={"decisions": fixed}), [note]
