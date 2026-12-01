import json

from novel2storyboard.pipeline.nodes.n5_storyboard import (
    StoryboardReply,
    check_coverage,
    n5_input,
    parse_shots_leniently,
    parse_storyboard_reply,
)


def shots(data: dict, scene: int) -> list[dict]:
    return data["scenes"][scene]["shots"]


def coverage_codes(data: dict, script) -> list[str]:
    return [i.code for i in check_coverage(StoryboardReply.model_validate(data), script)]


def test_valid_reply_parses_and_covers_script(reply_text, reply_data, scripts):
    reply, issues = parse_storyboard_reply(reply_text("n5_E01"))
    assert issues == [] and reply is not None
    assert [len(s.shots) for s in reply.scenes] == [3, 6]
    assert check_coverage(reply, scripts["E01"]) == []
    second = StoryboardReply.model_validate(reply_data("n5_E02"))
    assert check_coverage(second, scripts["E02"]) == []


def test_reply_with_status_or_shot_id_is_rejected(reply_data):
    # 反目标：模型不能自称“已审核”，也不能自己编编号
    data = reply_data("n5_E01")
    shots(data, 0)[1]["status"] = "approved"
    shots(data, 0)[1]["shot_id"] = "E01-S01-K99"
    shots(data, 1)[0]["edited_by_human"] = True
    reply, issues = parse_storyboard_reply(json.dumps(data, ensure_ascii=False))
    assert reply is None
    assert [i.code for i in issues] == ["unknown_field"] * 3
    assert issues[0].where == "第 1 场第 2 个镜头的 status"
    assert issues[2].where == "第 2 场第 1 个镜头的 edited_by_human"


def test_reply_with_dialogue_text_is_rejected(reply_data):
    # 反目标：台词只能由程序从剧本复制，模型没有地方写台词
    data = reply_data("n5_E01")
    shots(data, 1)[1]["dialogues"] = [
        {"type": "dialogue", "speaker_id": "C01", "text": "改过的台词"}
    ]
    reply, issues = parse_storyboard_reply(json.dumps(data, ensure_ascii=False))
    assert reply is None and issues[0].code == "unknown_field"


def test_spoken_line_not_covered(reply_data, scripts):
    data = reply_data("n5_E01")
    shots(data, 0)[1]["line_ids"] = ["E01-L002"]  # 漏掉了 L003 这句内心独白
    found = check_coverage(StoryboardReply.model_validate(data), scripts["E01"])
    assert [i.code for i in found] == ["line_not_covered"]
    assert "E01-L003" in found[0].message and found[0].where == "第 1 场"


def test_spoken_line_covered_twice(reply_data, scripts):
    data = reply_data("n5_E01")
    shots(data, 0)[2]["line_ids"] = ["E01-L003", "E01-L004", "E01-L005"]
    assert coverage_codes(data, scripts["E01"]) == ["line_covered_twice"]


def test_action_line_may_be_covered_twice_but_not_zero_times(reply_data, scripts):
    data = reply_data("n5_E01")
    shots(data, 0)[1]["line_ids"] = ["E01-L001", "E01-L002", "E01-L003"]  # L001 是动作行
    assert coverage_codes(data, scripts["E01"]) == []
    data = reply_data("n5_E01")
    del shots(data, 1)[5]  # 最后一个镜头，唯一引用动作行 L014
    assert coverage_codes(data, scripts["E01"]) == ["line_not_covered"]


def test_line_from_other_scene_and_unknown_line(reply_data, scripts):
    data = reply_data("n5_E01")
    shots(data, 0)[2]["line_ids"].append("E01-L006")  # 属于第 2 场
    assert coverage_codes(data, scripts["E01"]) == ["line_from_other_scene"]
    data = reply_data("n5_E01")
    shots(data, 0)[2]["line_ids"].append("E01-L999")
    found = check_coverage(StoryboardReply.model_validate(data), scripts["E01"])
    assert [i.code for i in found] == ["unknown_line"]
    assert found[0].where == "第 1 场第 3 个镜头的 line_ids"


def test_lines_of_a_shot_must_be_contiguous(reply_data, scripts):
    data = reply_data("n5_E01")
    shots(data, 0)[0]["line_ids"] = ["E01-L001", "E01-L004"]
    assert coverage_codes(data, scripts["E01"]) == ["lines_not_contiguous"]


def test_shots_must_follow_script_order(reply_data, scripts):
    data = reply_data("n5_E01")
    first = shots(data, 0)
    first[0], first[1] = first[1], first[0]
    assert coverage_codes(data, scripts["E01"]) == ["shots_out_of_order"]


def test_scenes_must_match_script_scenes(reply_data, scripts):
    data = reply_data("n5_E01")
    del data["scenes"][1]
    assert coverage_codes(data, scripts["E01"]) == ["scene_mismatch"]
    data = reply_data("n5_E01")
    data["scenes"][1]["scene_id"] = "E01-S09"
    assert coverage_codes(data, scripts["E01"]) == ["scene_mismatch"]


def test_lenient_parse_keeps_good_shots_when_one_is_bad(reply_data):
    data = reply_data("n5_E01")
    shots(data, 0)[1]["shot_size"] = "特写"
    items, usable = parse_shots_leniently(json.dumps(data, ensure_ascii=False))
    assert usable and len(items) == 9
    assert [item.draft is None for item in items] == [False, True] + [False] * 7
    assert items[1].line_ids == ["E01-L002", "E01-L003"]
    assert (items[3].scene_id, items[3].index) == ("E01-S02", 0)


def test_lenient_parse_reports_unusable_structure():
    for text in ["不是 JSON", "[]", '{"scenes": "x"}', '{"scenes": [{"scene_id": "E01-S01"}]}']:
        assert parse_shots_leniently(text) == ([], False), text


def test_n5_input_has_script_lines_but_no_appearance(n5_context):
    data = n5_input(n5_context())
    assert data["scenes"][0]["lines"][0]["line_id"] == "E01-L001"
    assert data["scenes"][1]["location"] == "顾家老宅书房"
    assert data["settings"] == {"aspect_ratio": "9:16", "max_shot_duration_sec": 8}
    assert data["characters"][0]["character_id"] == "C01"
    assert "泪痣" not in str(data) and "plot_point_id" not in str(data)


def test_prompt_mentions_every_draft_field(assert_prompt_covers):
    assert_prompt_covers("n5", StoryboardReply)
