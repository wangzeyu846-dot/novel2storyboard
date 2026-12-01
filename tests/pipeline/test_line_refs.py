"""保存、确认和保留复用原有行引用规则；旧作品没有行号仍可用。"""

import pytest

from novel2storyboard.pipeline.edits import save_board
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.review import confirm_review2
from novel2storyboard.pipeline.runner import keep_as_valid
from novel2storyboard.schema.common import ValidationIssue


def check(doc, script):
    from novel2storyboard.pipeline.line_refs import check_line_refs

    return check_line_refs(doc, script)


def test_line_refs_preserve_error_order_and_do_not_mutate(finished):
    store, _ = finished
    doc = load_episode(store, "n5/E01")
    script = store.read("n4/E01", Script)
    first, second = doc.episode.scenes[0].shots[:2]
    first.line_ids = ["E01-L999", script.all_lines()[0].line_id, "E01-L998"]
    second.line_ids = ["E02-L001", "E01-L999"]
    before = doc.model_dump(), script.model_dump()
    assert check(doc, script) == [
        ValidationIssue(
            "unknown_line_id",
            shot_id,
            f"镜头引用了本集剧本里没有的行：{line_id}。剧本已重新生成，请重新生成本集分镜",
        )
        for shot_id, line_id in [
            (first.shot_id, "E01-L999"),
            (first.shot_id, "E01-L998"),
            (second.shot_id, "E02-L001"),
            (second.shot_id, "E01-L999"),
        ]
    ]
    assert (doc.model_dump(), script.model_dump()) == before


@pytest.mark.parametrize("legacy", [None, []])
def test_line_refs_preserve_legacy_none(finished, legacy):
    store, _ = finished
    doc = load_episode(store, "n5/E01")
    for scene in doc.episode.scenes:
        for shot in scene.shots:
            shot.line_ids = legacy
    assert check(doc, store.read("n4/E01", Script)) == []


def test_line_refs_accept_valid_current_script(finished):
    store, _ = finished
    assert check(load_episode(store, "n5/E01"), store.read("n4/E01", Script)) == []


@pytest.mark.parametrize("operation", ["save", "confirm", "keep"])
@pytest.mark.parametrize("legacy", [False, True], ids=["当前行号", "旧作品"])
def test_valid_and_legacy_lines_remain_usable(finished, source, config, operation, legacy):
    store, llm = finished
    doc = load_episode(store, "n5/E01")
    if legacy:
        for scene in doc.episode.scenes:
            for shot in scene.shots:
                shot.line_ids = None
        store.write_as_author("n5/E01", doc)
    calls = len(llm.calls)
    if operation == "save":
        assert save_board(store, "E01", doc, source, config) == []
    elif operation == "confirm":
        assert confirm_review2(store, "E01", source, config).ok
    else:
        store.mark_stale("n5/E01", "待作者确认")
        assert keep_as_valid(store, "n5/E01", source, config).ok
        assert store.state("n5/E01").stale_reason is None
    assert len(llm.calls) == calls


@pytest.mark.parametrize("broken", [False, True], ids=["剧本缺失", "剧本损坏"])
def test_keep_rejects_unreadable_script_without_changing_state(finished, source, config, broken):
    store, _ = finished
    if broken:
        store.path("n4/E01").write_text("{坏文件", encoding="utf-8")
    else:
        store.path("n4/E01").unlink()
    store.mark_stale("n5/E01", "保留原过期原因")
    before = store.state("n5/E01"), store.read_text("n5/E01")
    result = keep_as_valid(store, "n5/E01", source, config)
    assert not result.ok
    assert result.issues[0].code == ("invalid_json" if broken else "missing_artifact")
    assert (store.state("n5/E01"), store.read_text("n5/E01")) == before
