"""有名角色不在对应情节点的人物里时，提示作者（ADR-023）。只提示，不退回重试。"""

from dataclasses import replace

from novel2storyboard.pipeline.nodes.n4_script import ScriptReply, check_script
from novel2storyboard.pipeline.nodes.n6_assemble import (
    StoryboardReply,
    assemble_episode,
    check_storyboard,
)
from novel2storyboard.pipeline.nodes.presence import shot_presence_warnings
from novel2storyboard.schema import CROWD_CHARACTER_ID


def _absent_card(bible, names: list[str]) -> str:
    """找一张姓名和别名都不在 names 里的有名角色卡。"""
    for card in bible.characters:
        if card.character_id != CROWD_CHARACTER_ID and not (
            {card.name, *card.aliases} & set(names)
        ):
            return card.character_id
    raise AssertionError("示例设定库里找不到不在场的角色")


def _presence(warnings: list[str]) -> list[str]:
    return [w for w in warnings if "不在对应情节点的人物里" in w]


def test_script_speaker_absent_from_plot_point_is_flagged(
    n4_context, reply_data, points_by_id, bible
):
    ctx = replace(n4_context(), plot_points=points_by_id)
    data = reply_data("n4_E01")
    assert _presence(check_script(ScriptReply.model_validate(data), ctx).warnings) == []

    scene = data["scenes"][0]
    index = next(i for i, line in enumerate(scene["lines"]) if line["type"] == "dialogue")
    line = scene["lines"][index]
    absent = _absent_card(bible, points_by_id[line["plot_point_id"]].characters)
    line["speaker_id"] = absent
    result = check_script(ScriptReply.model_validate(data), ctx)
    assert result.issues == []  # 只提示，不退回
    found = _presence(result.warnings)
    assert len(found) == 1 and f"第 1 场第 {index + 1} 行" in found[0] and "路人" in found[0]

    line["speaker_id"] = CROWD_CHARACTER_ID  # 无名的人用路人卡，不提示
    assert _presence(check_script(ScriptReply.model_validate(data), ctx).warnings) == []


def test_script_check_without_plot_points_gives_no_presence_warnings(n4_context, reply_data):
    """作者在界面里重查剧本时可能没有情节点：没有依据就不提示。"""
    data = reply_data("n4_E01")
    assert _presence(check_script(ScriptReply.model_validate(data), n4_context()).warnings) == []


def test_named_character_absent_from_shot_plot_points_is_flagged(
    n5_context, reply_data, scripts, points_by_id, bible
):
    ctx = n5_context()
    data = reply_data("n5_E01")
    assert _presence(check_storyboard(StoryboardReply.model_validate(data), ctx).warnings) == []

    shot = data["scenes"][0]["shots"][0]
    lines = {line.line_id: line for line in scripts["E01"].all_lines()}
    names = [
        n for lid in shot["line_ids"] for n in points_by_id[lines[lid].plot_point_id].characters
    ]
    absent = _absent_card(bible, names)
    extra = {"character_id": absent, "expression": "平静", "pose_position": "画面右侧"}
    shot["characters"].append(extra)
    result = check_storyboard(StoryboardReply.model_validate(data), ctx)
    assert result.issues == []
    found = _presence(result.warnings)
    assert len(found) == 1 and "第 1 场第 1 个镜头" in found[0]

    extra["character_id"] = CROWD_CHARACTER_ID
    assert _presence(check_storyboard(StoryboardReply.model_validate(data), ctx).warnings) == []


def test_presence_checks_saved_episode(n5_context, reply_data, scripts, points_by_id, bible):
    """作者改完分镜后可以重查：对保存的分镜得到的提示，和对草稿的相同（ADR-028）。"""
    ctx = n5_context()
    data = reply_data("n5_E01")
    shot = data["scenes"][0]["shots"][0]
    lines = {line.line_id: line for line in scripts["E01"].all_lines()}
    names = [
        n for lid in shot["line_ids"] for n in points_by_id[lines[lid].plot_point_id].characters
    ]
    shot["characters"].append(
        {"character_id": _absent_card(bible, names), "expression": "平静", "pose_position": "右"}
    )
    reply = StoryboardReply.model_validate(data)
    doc = assemble_episode(reply, ctx)
    from_draft = shot_presence_warnings(reply, ctx)
    assert len(from_draft) == 1
    assert shot_presence_warnings(doc.episode, ctx) == from_draft

    # 旧文件没有 line_ids：没有依据，跳过这个镜头
    doc.episode.scenes[0].shots[0].line_ids = None
    assert shot_presence_warnings(doc.episode, ctx) == []


# ---- 叙述者的话被安到角色头上（ADR-024）：只提示，不退回 ----


def _narrator(warnings: list[str]) -> list[str]:
    return [w for w in warnings if "叙述者" in w]


def _first_dialogue(data: dict) -> tuple[int, dict]:
    lines = data["scenes"][0]["lines"]
    index = next(i for i, line in enumerate(lines) if line["type"] == "dialogue")
    return index, lines[index]


def _without_characters(points_by_id: dict, point_id: str) -> dict:
    """把一个情节点的人物清空：章节理解对叙述者的议论就是这样写的。"""
    point = points_by_id[point_id].model_copy(update={"characters": []})
    return {**points_by_id, point_id: point}


def test_script_line_on_plot_point_without_characters_suggests_narration(
    n4_context, reply_data, points_by_id
):
    data = reply_data("n4_E01")
    index, line = _first_dialogue(data)
    points = _without_characters(points_by_id, line["plot_point_id"])
    result = check_script(
        ScriptReply.model_validate(data), replace(n4_context(), plot_points=points)
    )
    assert result.issues == []
    found = _narrator(result.warnings)
    assert len(found) == 1
    assert f"第 1 场第 {index + 1} 行" in found[0] and "旁白" in found[0]
    assert (
        points[line["plot_point_id"]].summary.rstrip("。") in found[0]
    )  # 附上摘要，作者一眼能认出是谁在说
    assert "路人卡" not in found[0]

    line["type"], line["speaker_id"] = "narration", None  # 改成旁白，不再提示
    result = check_script(
        ScriptReply.model_validate(data), replace(n4_context(), plot_points=points)
    )
    assert _narrator(result.warnings) == []


def test_shot_on_plot_point_without_characters_points_back_to_script(
    n5_context, reply_data, scripts, points_by_id
):
    ctx = n5_context()
    data = reply_data("n5_E01")
    shot = data["scenes"][0]["shots"][0]
    assert shot["characters"], "示例第 1 个镜头要有出镜角色"
    lines = {line.line_id: line for line in scripts["E01"].all_lines()}
    points = dict(points_by_id)
    for line_id in shot["line_ids"]:
        points = _without_characters(points, lines[line_id].plot_point_id)
    result = check_storyboard(
        StoryboardReply.model_validate(data), replace(ctx, plot_points=points)
    )
    assert result.issues == []
    found = _narrator(result.warnings)
    assert found and all("第 1 场第 1 个镜头" in w and "剧本" in w for w in found)


def test_inner_monologue_naming_the_speaker_is_flagged(n4_context, reply_data, points_by_id, bible):
    data = reply_data("n4_E01")
    index, line = _first_dialogue(data)
    name = next(c.name for c in bible.characters if c.character_id == line["speaker_id"])
    line["type"], line["text"] = "inner", f"可{name}到底是谁？"
    ctx = replace(n4_context(), plot_points=points_by_id)
    found = _narrator(check_script(ScriptReply.model_validate(data), ctx).warnings)
    assert len(found) == 1 and f"第 1 场第 {index + 1} 行" in found[0] and name in found[0]

    # 没有情节点可查时也能用：作者在界面里重查剧本
    assert (
        len(_narrator(check_script(ScriptReply.model_validate(data), n4_context()).warnings)) == 1
    )

    line["type"] = "dialogue"  # 对白里自报姓名很常见，不提示
    assert _narrator(check_script(ScriptReply.model_validate(data), ctx).warnings) == []


def test_one_warning_per_line_when_both_signals_fire(n4_context, reply_data, points_by_id, bible):
    data = reply_data("n4_E01")
    _, line = _first_dialogue(data)
    name = next(c.name for c in bible.characters if c.character_id == line["speaker_id"])
    line["type"], line["text"] = "inner", f"{name}不配。"
    points = _without_characters(points_by_id, line["plot_point_id"])
    result = check_script(
        ScriptReply.model_validate(data), replace(n4_context(), plot_points=points)
    )
    assert len(_narrator(result.warnings)) == 1
    assert _presence(result.warnings) == []  # 不再同时给“改用路人卡”


def test_presence_results_are_structured_per_shot(
    n5_context, reply_data, scripts, points_by_id, bible
):
    """按镜头位置返回结构化结果；文字提示只是它的展示形式，界面不用解析文字。"""
    from novel2storyboard.pipeline.nodes.presence import shot_presence_results

    ctx = n5_context()
    data = reply_data("n5_E01")
    shot = data["scenes"][0]["shots"][0]
    lines = {line.line_id: line for line in scripts["E01"].all_lines()}
    names = [
        n for lid in shot["line_ids"] for n in points_by_id[lines[lid].plot_point_id].characters
    ]
    shot["characters"].append(
        {"character_id": _absent_card(bible, names), "expression": "平静", "pose_position": "右"}
    )
    reply = StoryboardReply.model_validate(data)
    results = shot_presence_results(reply, ctx)
    assert [(r.scene_no, r.shot_no) for r in results] == [(1, 1)]
    assert [r.message for r in results] == shot_presence_warnings(reply, ctx)
