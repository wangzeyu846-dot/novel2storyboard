"""台词时长估算（设计文档 5.3）。

每秒 4 个字是初始值，之后要用真实的配音结果来校准。
"""

from collections.abc import Sequence

from novel2storyboard.schema.episode import Dialogue

CHARS_PER_SECOND: int = 4


def count_speech_chars(text: str) -> int:
    """统计要念出来的字数：只计汉字、字母和数字，标点和空格不计。"""
    return sum(1 for ch in text if ch.isalnum())


def estimate_speech_seconds(dialogues: Sequence[Dialogue]) -> float:
    """估算念完一个镜头里所有台词需要的秒数。"""
    total_chars = sum(count_speech_chars(d.text) for d in dialogues)
    return total_chars / CHARS_PER_SECOND
