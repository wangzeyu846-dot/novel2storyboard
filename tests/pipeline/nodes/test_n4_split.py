"""剧本超长台词由程序在标点处拆句（ADR-022）。"""

from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n4_script import ScriptReply, check_script, run_n4
from novel2storyboard.pipeline.nodes.n4_split import split_long_lines, split_text
from novel2storyboard.schema import count_speech_chars

# 评测里真实出现过、模型连续两次都没拆开的一句（devlog #60）
REAL_LINE = (
    "还有……刚才邓所给我发消息，让我今晚把档案室里云锦广场的晒图原件全部拿出来，明早送去碎纸。"
)


def test_split_keeps_every_character_and_respects_limit():
    pieces = split_text(REAL_LINE, 30)
    assert pieces is not None and len(pieces) == 2
    assert "".join(pieces) == REAL_LINE
    assert all(count_speech_chars(p) <= 30 for p in pieces)


def test_split_keeps_closing_quote_with_its_sentence():
    text = "他说：“我明天一早就走，你别送了。”" + "她" * 20 + "，转身进了屋。"
    pieces = split_text(text, 20)
    assert pieces is not None and "".join(pieces) == text
    assert pieces[0].endswith("”")


def test_no_punctuation_to_split_on_returns_none():
    assert split_text("字" * 31, 30) is None
    assert split_text("前面一句，" + "字" * 31, 30) is None  # 有一段本身就超长


def test_short_text_is_left_alone():
    assert split_text("你好，我是林晚。", 30) == ["你好，我是林晚。"]


def _with_line(reply_data, text: str, line_type: str = "dialogue") -> dict:
    data = reply_data("n4_E01")
    line = data["scenes"][0]["lines"][4]
    line["text"] = text
    if line_type == "action":
        line["type"], line["speaker_id"] = "action", None
    return data


def test_long_line_becomes_consecutive_lines_with_same_fields(n4_context, reply_data):
    data = _with_line(reply_data, REAL_LINE)
    original = dict(data["scenes"][0]["lines"][4])
    reply, notes = split_long_lines(ScriptReply.model_validate(data), n4_context())
    lines = reply.scenes[0].lines
    assert len(lines) == len(data["scenes"][0]["lines"]) + 1
    assert lines[4].text + lines[5].text == REAL_LINE
    for piece in lines[4:6]:
        assert (piece.type, piece.speaker_id, piece.emotion, piece.plot_point_id) == (
            original["type"],
            original.get("speaker_id"),
            original.get("emotion"),
            original["plot_point_id"],
        )
    assert check_script(reply, n4_context()).issues == []
    assert len(notes) == 1 and "拆" in notes[0] and "原话" in notes[0]


def test_unsplittable_line_is_left_for_the_model(n4_context, reply_data):
    data = _with_line(reply_data, "字" * 31)
    reply, notes = split_long_lines(ScriptReply.model_validate(data), n4_context())
    assert notes == []
    assert [i.code for i in check_script(reply, n4_context()).issues] == ["line_too_long"]


def test_action_lines_are_never_split(n4_context, reply_data):
    data = _with_line(reply_data, "他" * 20 + "，" + "她" * 20 + "。", line_type="action")
    reply, notes = split_long_lines(ScriptReply.model_validate(data), n4_context())
    assert notes == [] and len(reply.scenes[0].lines) == len(data["scenes"][0]["lines"])


def test_run_n4_splits_instead_of_retrying(n4_context, points_by_id, source, config, reply_data):
    import json

    data = _with_line(reply_data, REAL_LINE)
    llm = FakeLLM({"n4": [json.dumps(data, ensure_ascii=False)]})
    script, outcome = run_n4(n4_context(), points_by_id, source, llm, config)
    assert not script.degraded and len(llm.calls) == 1
    assert any("拆" in w for w in outcome.warnings)
