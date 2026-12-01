"""审核点 1 内部编辑入口：读最新草稿，改动通过校验才写回。"""

import pytest

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, chapter_key
from novel2storyboard.server.draft_edits import edit_draft


def test_prepare_draft_reads_latest_without_writing(staged_store, edit_json):
    from novel2storyboard.server.draft_edits import prepare_draft

    edit_json(staged_store, BIBLE_DRAFT, lambda d: d["characters"][1].update(name="新名字"))
    before = staged_store.path(BIBLE_DRAFT).read_bytes()
    state = staged_store.state(BIBLE_DRAFT)
    prepared = prepare_draft(
        staged_store,
        BIBLE_DRAFT,
        BibleDraft,
        lambda d: setattr(d.characters[0], "appearance", "新外貌"),
    )
    assert isinstance(prepared, BibleDraft)
    assert prepared.characters[0].appearance == "新外貌"
    assert prepared.characters[1].name == "新名字"
    assert staged_store.path(BIBLE_DRAFT).read_bytes() == before
    assert staged_store.state(BIBLE_DRAFT) == state


def test_prepare_draft_retains_structured_chinese_issues(staged_store):
    from novel2storyboard.server.draft_edits import DraftValidationError, prepare_draft

    before = staged_store.path(BIBLE_DRAFT).read_bytes()
    with pytest.raises(DraftValidationError) as caught:
        prepare_draft(
            staged_store,
            BIBLE_DRAFT,
            BibleDraft,
            lambda d: setattr(d.characters[0], "appearance", ""),
        )
    assert caught.value.key == BIBLE_DRAFT
    assert [(i.code, i.where) for i in caught.value.issues] == [
        ("invalid_value", "characters[0].appearance")
    ]
    assert "不能为空字符串" in caught.value.issues[0].message
    assert staged_store.path(BIBLE_DRAFT).read_bytes() == before


@pytest.mark.parametrize(
    ("key", "model", "collection", "field", "value", "where", "message"),
    [
        (
            chapter_key(1),
            ChapterUnderstanding,
            "plot_points",
            "summary",
            "字" * 41,
            "plot_points[0].summary",
            "长度不能超过 40 个字",
        ),
        (
            PLAN_DRAFT,
            EpisodePlan,
            "episodes",
            "synopsis",
            "字" * 151,
            "episodes[0].synopsis",
            "长度不能超过 150 个字",
        ),
        (PLAN_DRAFT, EpisodePlan, "episodes", "title", " ", "episodes[0].title", "不能为空字符串"),
        (
            PLAN_DRAFT,
            EpisodePlan,
            "episodes",
            "plot_point_ids",
            [],
            "episodes[0].plot_point_ids",
            "至少需要 1 项",
        ),
    ],
)
def test_prepare_draft_reuses_schema_limits(
    staged_store, key, model, collection, field, value, where, message
):
    from novel2storyboard.server.draft_edits import DraftValidationError, prepare_draft

    before = staged_store.path(key).read_bytes()
    with pytest.raises(DraftValidationError) as caught:
        prepare_draft(
            staged_store, key, model, lambda d: setattr(getattr(d, collection)[0], field, value)
        )
    assert [(i.code, i.where) for i in caught.value.issues] == [("invalid_value", where)]
    assert message in caught.value.issues[0].message
    assert staged_store.path(key).read_bytes() == before


def test_edit_draft_preserves_external_change_and_reopens_review(finished, source, config):
    store, _ = finished
    assert review1_is_current(store)
    latest = store.read(BIBLE_DRAFT, BibleDraft)
    latest.characters[0].default_outfit = "作者在窗口外改的服饰"
    store.write_as_author(BIBLE_DRAFT, latest)
    prior_state = store.state(BIBLE_DRAFT)

    def change(draft):
        draft.characters[0].appearance = "作者在窗口里改的外貌"

    assert edit_draft(store, BIBLE_DRAFT, BibleDraft, change) is None
    saved = store.read(BIBLE_DRAFT, BibleDraft).characters[0]
    assert saved.default_outfit == "作者在窗口外改的服饰"
    assert saved.appearance == "作者在窗口里改的外貌"
    assert store.state(BIBLE_DRAFT) == prior_state
    assert store.is_modified(BIBLE_DRAFT)
    assert not review1_is_current(store)
    assert confirm_review1(store, source, config).ok
    assert review1_is_current(store)


def test_edit_draft_does_not_write_invalid_change(staged_store):
    before = staged_store.path(BIBLE_DRAFT).read_bytes()
    state = staged_store.state(BIBLE_DRAFT)

    def change(draft):
        draft.characters[0].appearance = ""

    assert edit_draft(staged_store, BIBLE_DRAFT, BibleDraft, change)
    assert staged_store.path(BIBLE_DRAFT).read_bytes() == before
    assert staged_store.state(BIBLE_DRAFT) == state


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (StopIteration(), "找不到要修改的那一项"),
        (ValueError("镜书自定义错误"), "保存失败：镜书自定义错误"),
    ],
)
def test_edit_draft_does_not_write_if_change_fails(staged_store, error, message):
    before = staged_store.path(BIBLE_DRAFT).read_bytes()

    def change(draft):
        draft.characters[0].appearance = "改动了一半的外貌"
        raise error

    assert message in edit_draft(staged_store, BIBLE_DRAFT, BibleDraft, change)
    assert staged_store.path(BIBLE_DRAFT).read_bytes() == before


def test_edit_draft_leaves_unreadable_draft_untouched(staged_store):
    path = staged_store.path(BIBLE_DRAFT)
    path.write_text("{坏了", encoding="utf-8")

    def change(draft):
        pytest.fail("草稿读取失败后不应执行修改")

    assert "文件读不出来" in edit_draft(staged_store, BIBLE_DRAFT, BibleDraft, change)
    assert path.read_text(encoding="utf-8") == "{坏了"
