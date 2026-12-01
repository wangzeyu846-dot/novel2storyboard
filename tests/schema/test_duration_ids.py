import pytest

from novel2storyboard.schema.duration import (
    CHARS_PER_SECOND,
    count_speech_chars,
    estimate_speech_seconds,
)
from novel2storyboard.schema.episode import Dialogue
from novel2storyboard.schema.ids import make_id, next_seq_id


def test_chars_per_second_is_4():
    assert CHARS_PER_SECOND == 4


def test_count_ignores_punctuation_and_spaces():
    assert count_speech_chars("这封信，你打算瞒我到什么时候？") == 13
    assert count_speech_chars("OK 2个！") == 4
    assert count_speech_chars("……") == 0


def test_estimate_sums_all_dialogues():
    dialogues = [
        Dialogue(type="dialogue", speaker_id="C01", text="一二三四"),
        Dialogue(type="narration", speaker_id=None, text="五六七八"),
    ]
    assert estimate_speech_seconds(dialogues) == 2.0


def test_estimate_without_dialogue_is_zero():
    assert estimate_speech_seconds([]) == 0


def test_make_id():
    assert make_id("C", 1) == "C01"
    assert make_id("E01-S03-K", 5) == "E01-S03-K05"


def test_make_id_rejects_non_positive_seq():
    with pytest.raises(ValueError):
        make_id("C", 0)


def test_next_seq_id_uses_max_plus_one_not_count():
    # 删除过中间的镜头后，新编号不能和现存编号冲突
    assert next_seq_id("E01-S03-K", ["E01-S03-K01", "E01-S03-K05"]) == "E01-S03-K06"


def test_next_seq_id_empty_and_foreign_prefix():
    assert next_seq_id("C", []) == "C01"
    assert next_seq_id("E01-S03-K", ["E01-S04-K09"]) == "E01-S03-K01"


def test_next_seq_id_ignores_longer_ids_sharing_the_prefix():
    # 给剧集编号时，不能把场次、镜头编号里的数字算进来
    assert next_seq_id("E", ["E01", "E01-S03", "E01-S03-K05"]) == "E02"


def test_next_seq_id_beyond_width():
    assert next_seq_id("C", ["C99"]) == "C100"


def test_next_seq_id_only_counts_ids_that_are_exactly_prefix_plus_digits():
    # "C09-O01" 是角色 C09 的服饰编号，不是角色编号，不能把里面的 09 算进来
    assert next_seq_id("C", ["C02", "C09-O01"]) == "C03"
