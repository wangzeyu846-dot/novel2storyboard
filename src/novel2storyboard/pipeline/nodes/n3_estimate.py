"""按原文估算一段情节拍成后有多少秒，分集计划按它分集（ADR-025）。

对白多的网文按原文字数分集，每集都超时长：念台词比演叙述慢得多。这里把原文分成
“引号里的对白”和“其余的叙述”，各乘一个每字秒数。系数是用两部作品 14 集已生成的
分镜拟合的（平均误差约 15 秒），只是粗估；以后有了真实配音，改配置里的系数即可。
原文对白不用引号时数不出对白，就按叙述估算。
"""

import re
from typing import Any

from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.schema.common import ValidationIssue

ESTIMATE_SLACK_SEC = 15  # 估算的平均误差：超过时长上限这么多才算超长

# 逐段匹配：引号很少跨段，没配对的引号不算，免得把整段叙述当成台词
_QUOTED = re.compile(r"“[^”]*”|「[^」]*」|『[^』]*』|\"[^\"]*\"")


def quoted_chars(text: str) -> int:
    """引号里的字数，引号本身也算（和原文字数的算法一致：每个字符都计）。"""
    return sum(len(m) for m in _QUOTED.findall(text))


def estimate_seconds(
    source: Source, chapter: int, paragraphs: tuple[int, int], targets: EpisodeTargets
) -> float:
    start, end = paragraphs
    texts = [p.text for p in source.chapter(chapter).paragraphs if start <= p.index <= end]
    quoted = sum(quoted_chars(t) for t in texts)
    other = sum(len(t) for t in texts) - quoted
    return targets.seconds_per_quoted_char * quoted + targets.seconds_per_other_char * other


def overlong_episodes(plan: Any, ctx: Any) -> list[ValidationIssue]:
    """分集计划的软问题：一集预计超过时长上限 15 秒以上（ADR-025）。

    模型拿到秒数也不会加总，所以把每个情节点的秒数列出来，让它看清该在哪里拆。
    只用到对象的字段，免得和 n3_plan 互相导入。
    """
    high = ctx.targets.duration_sec[1] + ESTIMATE_SLACK_SEC
    known = {p.plot_point_id: p for p in ctx.plot_points}
    issues: list[ValidationIssue] = []
    for index, episode in enumerate(plan.episodes, start=1):
        kept = set(episode.plot_point_ids)
        # 并进来的情节点也算，和给作者看的提示一致
        members = [
            d.plot_point_id
            for d in plan.decisions
            if (d.plot_point_id in kept or d.merged_into in kept) and d.plot_point_id in known
        ]
        seconds = {
            i: estimate_seconds(ctx.source, known[i].chapter, known[i].paragraphs, ctx.targets)
            for i in members
        }
        total = round(sum(seconds.values()))  # 先加再取整，和给作者看的提示一致
        if total > high:
            listed = "、".join(f"{i} {round(s)} 秒" for i, s in seconds.items())
            message = (
                f"按原文预计约 {total} 秒，超过了 {high} 秒。请拆成两集，或删除、合并一些情节点"
                f"（这一集各情节点的预计秒数：{listed}）"
            )
            issues.append(ValidationIssue("episode_too_long", f"第 {index} 集", message))
    return issues
