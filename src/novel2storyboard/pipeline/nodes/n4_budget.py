"""剧本台词总字数的提示（ADR-026）。

网文剧本 97% 的台词来自原文（原话或改写），超长是原文对白太密，只能删。自动删减验证过
两轮（devlog #64）：删多了丢线索，删少了进不了时长，模型把握不住分寸。所以超过上限只提示
作者，写明念台词要多少秒、可以先删什么；删减顺序同样写在剧本 Prompt 里。
"""

from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.schema.duration import CHARS_PER_SECOND

CUT_ORDER = (
    "先删寒暄和应答，再删和对白意思重复、没有新信息的内心独白，再把能用画面表现的旁白和台词"
    "改成动作行；推动剧情的台词（谁做了什么、线索、原因、威胁、冲突、人物的决定）保留原话，"
    "交代了新信息的内心独白和旁白也算推动剧情"
)


def dialogue_warning(spoken: int, targets: EpisodeTargets) -> str | None:
    low, high = targets.dialogue_chars
    if spoken > high:
        return (
            f"这一集的台词共约 {spoken} 字，超过上限 {high} 字，光念台词就要约 "
            f"{spoken / CHARS_PER_SECOND:.0f} 秒，一集很可能超过 {targets.duration_sec[1]} 秒。"
            f"审核时可以删减：{CUT_ORDER}"
        )
    if spoken < low:
        return f"这一集的台词共约 {spoken} 字，偏离了目标范围 {low}～{high} 字"
    return None
