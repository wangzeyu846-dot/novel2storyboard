import json
from pathlib import Path

import pytest

from novel2storyboard.pipeline.episode_io import load_episode, save_episode
from novel2storyboard.pipeline.store import RunStore, Status
from novel2storyboard.schema import (
    Dialogue,
    EpisodeDocument,
    SourceRef,
    StoryBible,
    make_fallback_shot,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
SOURCE_INDEX = {2: 20}


@pytest.fixture
def doc() -> EpisodeDocument:
    text = (FIXTURES / "example_episode.json").read_text(encoding="utf-8")
    return EpisodeDocument.model_validate(json.loads(text))


@pytest.fixture
def bible() -> StoryBible:
    text = (FIXTURES / "example_bible.json").read_text(encoding="utf-8")
    return StoryBible.model_validate(json.loads(text))


def save(store, doc, bible, status=Status.AWAITING_REVIEW):
    return save_episode(
        store, "n5/E01", doc, bible, SOURCE_INDEX, input_fingerprint="指纹", status=status
    )


def test_saved_file_reads_back_equal(tmp_path, doc, bible):
    store = RunStore(tmp_path)
    assert save(store, doc, bible) == []
    assert load_episode(store, "n5/E01") == doc
    state = store.state("n5/E01")
    assert (state.status, state.degraded, state.input_fingerprint) == (
        Status.AWAITING_REVIEW,
        False,
        "指纹",
    )


def test_rejects_format_errors(tmp_path, doc, bible):
    store = RunStore(tmp_path)
    doc.episode.scenes[0].shots[0].summary = ""  # 内存里的对象被改坏了
    issues = save(store, doc, bible)
    assert [i.code for i in issues] == ["invalid_value"]
    assert not store.exists("n5/E01")


def test_rejects_cross_issue_on_normal_shot(tmp_path, doc, bible):
    store = RunStore(tmp_path)
    doc.episode.scenes[0].shots[0].duration_sec = 9
    assert [i.code for i in save(store, doc, bible)] == ["duration_exceeds_max"]
    assert not store.exists("n5/E01")


def test_accepts_cross_issue_on_needs_human_shot_and_records_it(tmp_path, doc, bible):
    store = RunStore(tmp_path)
    long_lines = [Dialogue(type="dialogue", speaker_id="C01", text="字" * 30) for _ in range(2)]
    original = doc.episode.scenes[0].shots[0]
    doc.episode.scenes[0].shots[0] = make_fallback_shot(
        shot_id=original.shot_id,
        order=original.order,
        source_ref=SourceRef(chapter=2, paragraphs=(14, 16)),
        source_excerpt="原文片段",
        reasons=["模型多次输出不合格"],
        characters=original.characters,
        dialogues=long_lines,
    )
    assert doc.episode.scenes[0].shots[0].duration_sec == 15  # 超过 8 秒上限
    assert save(store, doc, bible) == []
    saved = load_episode(store, "n5/E01").episode.scenes[0].shots[0]
    assert saved.status == "needs_human"
    assert sum("超过单镜头上限" in issue for issue in saved.issues) == 1
    assert store.state("n5/E01").degraded is True
    # 再保存一次，问题不会重复追加
    assert save(store, load_episode(store, "n5/E01"), bible) == []
    again = load_episode(store, "n5/E01").episode.scenes[0].shots[0]
    assert again.issues == saved.issues
