"""按原文估算一个情节点拍成后有多少秒（ADR-025）。"""

import pytest

from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.pipeline.nodes.n3_estimate import estimate_seconds, quoted_chars


def test_quoted_chars_counts_common_quote_styles_with_their_marks():
    assert quoted_chars("他说：“走吧。”") == 5  # 引号本身也算，和原文字数的算法一致
    assert quoted_chars('「好」『对』"ok"') == 3 + 3 + 4
    assert quoted_chars("没有对白的叙述。") == 0


def test_quote_left_open_does_not_swallow_the_rest():
    # 引号没有配对时不算对白，免得把后面整段叙述都当成台词
    assert quoted_chars("他说：“走吧。后面全是叙述") == 0


def test_estimate_weighs_dialogue_more_than_narration(source):
    targets = EpisodeTargets()
    text = "".join(p.text for p in source.chapter(1).paragraphs if 1 <= p.index <= 5)
    quoted = sum(quoted_chars(p.text) for p in source.chapter(1).paragraphs if 1 <= p.index <= 5)
    assert quoted > 0
    expected = targets.seconds_per_quoted_char * quoted + targets.seconds_per_other_char * (
        len(text) - quoted
    )
    assert estimate_seconds(source, 1, (1, 5), targets) == pytest.approx(expected)


def test_estimate_follows_configured_rates(source):
    slow = EpisodeTargets(seconds_per_quoted_char=1.0, seconds_per_other_char=1.0)
    assert estimate_seconds(source, 1, (1, 3), slow) == pytest.approx(source.char_count(1, 1, 3))
