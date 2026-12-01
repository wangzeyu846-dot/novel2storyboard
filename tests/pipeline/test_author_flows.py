"""按“作者会怎么操作”写的端到端测试：手改文件、回头修改、重跑、确认。

每个测试对应独立审查（日志 #15）发现的一个问题。
"""

import json

from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.cost import estimate_cost
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.review import confirm_review1, confirm_review2, review1_is_current
from novel2storyboard.pipeline.runner import keep_as_valid, refresh_staleness, rerun, run
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN_DRAFT,
    SETTINGS,
    Status,
    board_key,
    chapter_key,
    script_key,
)
from novel2storyboard.schema import PLACEHOLDER

YES = lambda _estimate: True
NO = lambda _estimate: False


def go(store, llm, config):
    return run(store, llm, config, approve_cost=YES)


def shots(store, episode_id):
    doc = load_episode(store, board_key(episode_id))
    return [shot for scene in doc.episode.scenes for shot in scene.shots]


# ---- 严重 S1：过期的分镜不能被确认，也不能被报告为“全部完成” ----


def test_stale_board_cannot_be_approved(finished, config, source, edit_json):
    store, _ = finished
    # 改最后一集的标题；改前面某一集会让后一集也过期（剧本生成时读过上一集的梗概和钩子）
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新标题"))
    assert confirm_review1(store, source, config).ok
    result = confirm_review2(store, "E02", source, config)
    assert not result.ok
    assert result.issues[0].code == "stale"
    assert "rerun" in result.issues[0].message and "keep" in result.issues[0].message
    assert confirm_review2(store, "E01", source, config).ok  # 没受影响的那一集照常确认


def test_run_lists_stale_units_and_never_reports_done(finished, config, source, edit_json):
    store, llm = finished
    for episode_id in ("E01", "E02"):
        assert confirm_review2(store, episode_id, source, config).ok
    assert go(store, llm, config).stopped_at == "done"
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][1].update(title="新标题"))
    assert confirm_review1(store, source, config).ok
    report = go(store, llm, config)
    assert report.stopped_at == "review2"
    assert [key for key, _ in report.stale] == [script_key("E02"), board_key("E02")]
    assert "已过期" in report.reason


# ---- 重要 I6：已确认的分镜被手改后，要退回“等待审核” ----


def test_editing_approved_board_reopens_review(finished, config, source, edit_json):
    store, llm = finished
    for episode_id in ("E01", "E02"):
        assert confirm_review2(store, episode_id, source, config).ok
    edit_json(
        store,
        board_key("E01"),
        lambda d: d["episode"]["scenes"][0]["shots"][0]["characters"].append(
            {"character_id": "C99", "expression": "x", "pose_position": "x"}
        ),
    )
    report = go(store, llm, config)
    assert report.stopped_at == "review2"
    assert store.state(board_key("E01")).status == Status.AWAITING_REVIEW
    assert board_key("E01") in report.reason
    assert not confirm_review2(store, "E01", source, config).ok  # C99 不存在，确认不通过


# ---- 重要 I1：重跑之前要先估算费用、等确认 ----


def test_rerun_asks_for_cost_first(finished, config, reply_text):
    store, _ = finished
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    seen = []
    report = rerun(
        store, board_key("E01"), llm, config, approve_cost=lambda e: seen.append(e) or False
    )
    assert llm.calls == [] and report.ran == [] and "费用" in report.reason
    assert seen[0].calls == 1 and seen[0].max_cost > 0


# ---- 重要 I2：审核点 1 失效时，第二段的重跑和确认都要拒绝 ----


def test_stage2_rerun_and_approve_refused_when_review1_edited(
    finished, config, source, edit_json, reply_text
):
    store, _ = finished
    edit_json(store, BIBLE_DRAFT, lambda d: d["characters"][0].update(appearance="改了外貌"))
    assert not review1_is_current(store)
    llm = FakeLLM({"n4": [reply_text("n4_E01")]})
    report = rerun(store, script_key("E01"), llm, config, approve_cost=YES)
    assert llm.calls == [] and "审核点 1" in report.reason
    result = confirm_review2(store, "E02", source, config)
    assert not result.ok and result.issues[0].code == "review1_not_current"
    assert not keep_as_valid(store, script_key("E01"), source, config).ok


# ---- 重要 I3：剧本降级后，作者修好剧本，分镜要能正常重跑；坏剧本要在调用模型之前被拦住 ----


def _fixed_script_board_reply(store) -> str:
    script = json.loads(store.read_text(script_key("E01")))
    scenes = [
        {
            "scene_id": scene["scene_id"],
            "shots": [
                {
                    "line_ids": [line["line_id"]],
                    "beat": "setup",
                    "summary": "补写后的镜头",
                    "shot_size": "medium",
                    "camera_angle": "eye_level",
                    "camera_movement": "static",
                    "keyframe": "画面",
                    "action": "无明显动作",
                    "duration_sec": 3,
                    "characters": [],
                }
                for line in scene["lines"]
            ],
        }
        for scene in script["scenes"]
    ]
    return json.dumps({"scenes": scenes}, ensure_ascii=False)


def test_fixed_degraded_script_is_used_for_storyboard(
    fresh_store, config, full_replies, source, edit_json
):
    replies = full_replies()
    replies["n4"] = ["坏的"] * 3 + replies["n4"][1:]
    replies["n5"] = replies["n5"][1:]
    store, llm = fresh_store, FakeLLM(replies)
    go(store, llm, config)
    confirm_review1(store, source, config)
    go(store, llm, config)
    assert {s.status for s in shots(store, "E01")} == {"needs_human"}

    def fill_in(d):
        for scene in d["scenes"]:
            scene["summary"] = "作者补写的场次概要"
            for line in scene["lines"]:
                line["text"] = line["text"].replace(PLACEHOLDER, "作者补写：")

    edit_json(store, script_key("E01"), fill_in)
    again = FakeLLM({"n5": [_fixed_script_board_reply(store)]})
    report = rerun(store, board_key("E01"), again, config, approve_cost=YES)
    assert report.ran == [board_key("E01")], report.reason
    assert [node for node, _ in again.calls] == ["n5"]
    assert {s.status for s in shots(store, "E01")} == {"draft"}


def test_broken_script_is_reported_before_calling_model(finished, config, edit_json, reply_text):
    store, _ = finished
    edit_json(store, script_key("E01"), lambda d: d["scenes"][0].update(location_id="L09"))
    llm = FakeLLM({"n5": [reply_text("n5_E01")] * 3})
    report = rerun(store, board_key("E01"), llm, config, force=True, approve_cost=YES)
    assert llm.calls == [] and report.ran == []
    assert "L09" in report.reason and "剧本" in report.reason
    assert store.state(board_key("E01")).status == Status.FAILED


# ---- 重要 I4：审核点 1 之后删除情节点，不能让程序崩溃 ----


def test_deleting_plot_point_after_review1_does_not_crash(
    finished, config, source, edit_json, tmp_path
):
    store, llm = finished
    edit_json(store, chapter_key(1), lambda d: d["plot_points"].pop())  # 删掉 P01-04
    assert refresh_staleness(store, source, config) == []
    report = go(store, llm, config)
    assert report.stopped_at == "review1" and "重新确认" in report.reason
    assert not keep_as_valid(store, script_key("E01"), source, config).ok
    lines: list[str] = []
    args = ["status", "--run", str(store.root), "--config", str(tmp_path / "unused.toml")]
    assert main(args, out=lines.append) == 0


# ---- 重要 I5：确认审核点 1 时，要检查作者手写的编号 ----


def test_review1_rejects_duplicate_episode_ids(staged_store, source, config, edit_json):
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["episodes"][1].update(episode_id="E01"))
    result = confirm_review1(staged_store, source, config)
    assert not result.ok and "duplicate_id" in [i.code for i in result.issues]


def test_review1_rejects_badly_formatted_episode_id(staged_store, source, config, edit_json):
    edit_json(staged_store, PLAN_DRAFT, lambda d: d["episodes"][1].update(episode_id="第二集"))
    result = confirm_review1(staged_store, source, config)
    assert not result.ok and "invalid_id" in [i.code for i in result.issues]


def test_review1_rejects_duplicate_plot_point_ids(staged_store, source, config, edit_json):
    def duplicate(d):
        copy = dict(d["plot_points"][1])
        copy["paragraphs"] = [5, 5]
        d["plot_points"].insert(2, copy)

    edit_json(staged_store, chapter_key(1), duplicate)
    result = confirm_review1(staged_store, source, config)
    assert not result.ok and "duplicate_id" in [i.code for i in result.issues]


def test_review1_rejects_plot_point_in_wrong_chapter(staged_store, source, config, edit_json):
    edit_json(staged_store, chapter_key(1), lambda d: d["plot_points"][0].update(chapter=3))
    assert not confirm_review1(staged_store, source, config).ok
    edit_json(
        staged_store,
        chapter_key(1),
        lambda d: d["plot_points"][0].update(chapter=1, plot_point_id="P99-01"),
    )
    result = confirm_review1(staged_store, source, config)
    assert not result.ok and "invalid_id" in [i.code for i in result.issues]


# ---- 重要 I7：重跑对人工修改的保护，不只针对分镜 ----


def test_rerun_protects_hand_edited_script_and_plan(finished, config, edit_json, reply_text):
    store, _ = finished
    edit_json(
        store, script_key("E01"), lambda d: d["scenes"][0]["lines"][0].update(text="作者改的")
    )
    llm = FakeLLM({"n4": [reply_text("n4_E01")], "n3": [reply_text("n3")]})
    report = rerun(store, script_key("E01"), llm, config, approve_cost=YES)
    assert report.ran == [] and script_key("E01") in report.reason
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][0].update(hook="作者改的钩子"))
    report = rerun(store, PLAN_DRAFT, llm, config, approve_cost=YES)
    assert report.ran == [] and llm.calls == []


# ---- 次要问题 ----


def test_rerun_unknown_key_is_reported_in_chinese(finished, config):
    store, llm = finished
    for key in ("n1/ch09", "n4/E1", "n9/x"):
        report = rerun(store, key, llm, config, approve_cost=YES)
        assert report.ran == [] and "不认识" in report.reason, key


def test_no_cost_prompt_when_waiting_for_review1(fresh_store, config, full_replies, source):
    go(fresh_store, FakeLLM(full_replies()), config)
    assert estimate_cost(source, fresh_store, config).calls == 0


def test_editing_settings_reopens_review1(finished, edit_json):
    store, _ = finished
    assert review1_is_current(store)
    edit_json(store, SETTINGS, lambda d: d.update(max_shot_duration_sec=6))
    assert not review1_is_current(store)


def test_keep_warns_when_dialogue_differs_from_script(finished, config, source, edit_json):
    store, _ = finished
    edit_json(
        store, script_key("E01"), lambda d: d["scenes"][0]["lines"][4].update(text="原来是这样。")
    )
    edit_json(store, PLAN_DRAFT, lambda d: d["episodes"][0].update(title="新标题"))
    assert confirm_review1(store, source, config).ok
    refresh_staleness(store, source, config)
    result = keep_as_valid(store, board_key("E01"), source, config)
    assert result.ok and "原来是这样。" in result.warnings[0]


def test_rerun_n5_still_allows_stale_readable_n4(finished, config, source, reply_text):
    store, _ = finished
    store.set_input_fingerprint(script_key("E01"), "较早的上游指纹")
    refresh_staleness(store, source, config)
    assert store.state(script_key("E01")).stale_reason
    before = store.read_text(script_key("E01"))
    llm = FakeLLM({"n5": [reply_text("n5_E01")]})
    report = rerun(store, board_key("E01"), llm, config, approve_cost=YES)
    assert report.ran == [board_key("E01")], report.reason
    assert [node for node, _ in llm.calls] == ["n5"]
    assert store.read_text(script_key("E01")) == before
    assert store.state(script_key("E01")).stale_reason
