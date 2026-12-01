"""审核草稿修改只更新目标项；使用临时作品，不开放服务写入口。"""

import pytest

from novel2storyboard.pipeline.nodes.n1_understand import ChapterUnderstanding
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.store import BIBLE_DRAFT, PLAN_DRAFT, ArtifactError, chapter_key
from novel2storyboard.server.errors import ServiceError


@pytest.mark.parametrize(
    ("index", "key", "model", "collection", "id_field"),
    [
        (0, chapter_key(1), ChapterUnderstanding, "plot_points", "plot_point_id"),
        (2, BIBLE_DRAFT, BibleDraft, "characters", "character_id"),
        (3, BIBLE_DRAFT, BibleDraft, "locations", "location_id"),
        (4, PLAN_DRAFT, EpisodePlan, "episodes", "episode_id"),
    ],
)
def test_value_changes_preserve_other_latest_items(
    staged_store,
    apply_review1,
    review1_changes,
    review1_disk,
    edit_json,
    index,
    key,
    model,
    collection,
    id_field,
):
    request = review1_changes[index]
    draft = staged_store.read(key, model)
    target_id = getattr(getattr(draft, collection)[0], id_field)
    if index == 0:
        request["plotPointId"] = target_id
    changed_field = next(iter(request["values"]))
    edit_json(staged_store, key, lambda d: d[collection][1].update({changed_field: "外部新内容"}))
    before = review1_disk()
    expected = staged_store.read(key, model).model_dump()
    # 期望值用核心字段逐个写明，避免测试重复适配实现。
    replacements = {
        0: {
            "summary": "作者补充的情节点",
            "paragraphs": (1, 2),
            "importance": "core",
            "characters": ["林晚"],
            "location": None,
        },
        2: {
            "name": "林晚",
            "aliases": ["太太"],
            "role": "protagonist",
            "appearance": "黑色长发",
            "appearance_basis": "from_text",
            "default_outfit": "浅色长裙",
            "outfit_basis": "inferred",
            "personality": None,
        },
        3: {
            "name": "书房",
            "aliases": [],
            "description": "亮着一盏台灯",
            "description_basis": "from_text",
        },
        4: {
            "title": "雨夜",
            "synopsis": "林晚回来找信。",
            "hook": "信是谁留下的？",
            "plot_point_ids": ["P01-03"],
        },
    }
    expected[collection][0].update(replacements[index])
    assert apply_review1(request) is None
    assert staged_store.read(key, model).model_dump() == expected
    after = review1_disk()
    assert {p for p in before if before[p] != after[p]} == {
        staged_store.path(key).relative_to(staged_store.root)
    }


def test_add_point_allocates_id_and_stably_sorts(staged_store, apply_review1, review1_changes):
    key = chapter_key(1)
    before = staged_store.read(key, ChapterUnderstanding)
    request = review1_changes[0]
    request["values"]["paragraphs"] = list(before.plot_points[1].paragraphs)
    apply_review1(request)
    saved = staged_store.read(key, ChapterUnderstanding)
    assert [p.plot_point_id for p in saved.plot_points] == [
        "P01-01",
        "P01-02",
        "P01-05",
        "P01-03",
        "P01-04",
    ]
    assert saved.plot_points[2].chapter == 1
    assert saved.model_dump(exclude={"plot_points"}) == before.model_dump(exclude={"plot_points"})
    assert [p for p in saved.plot_points if p.plot_point_id != "P01-05"] == before.plot_points


def test_updating_point_does_not_reorder_or_replace_business_checks(
    staged_store, source, config, apply_review1, review1_changes
):
    request = review1_changes[0]
    request.update(plotPointId="P01-04")
    request["values"]["paragraphs"] = [0, 1]
    apply_review1(request)
    saved = staged_store.read(chapter_key(1), ChapterUnderstanding)
    assert [p.plot_point_id for p in saved.plot_points] == ["P01-01", "P01-02", "P01-03", "P01-04"]
    codes = {i.code for i in recheck_review1(staged_store, source, config)[1]}
    assert {"paragraph_out_of_range", "plot_points_out_of_order"} <= codes


@pytest.mark.parametrize(
    "index,field",
    [
        (0, "plotPointId"),
        (1, "plotPointId"),
        (2, "characterId"),
        (3, "locationId"),
        (4, "episodeId"),
        (5, "plotPointId"),
    ],
)
def test_missing_target_is_rejected(apply_review1, review1_changes, review1_disk, index, field):
    request = review1_changes[index]
    request[field] = "不存在"
    before = review1_disk()
    with pytest.raises(ServiceError) as caught:
        apply_review1(request)
    assert caught.value.issues[0].code == "review1_target_missing"
    assert review1_disk() == before


@pytest.mark.parametrize("chapter", [2, 99])
def test_point_must_belong_to_requested_chapter(
    apply_review1, review1_changes, review1_disk, chapter
):
    request = review1_changes[1]
    request["chapter"] = chapter
    before = review1_disk()
    with pytest.raises(ServiceError) as caught:
        apply_review1(request)
    assert caught.value.issues[0].code == "review1_target_missing"
    assert review1_disk() == before


def test_builtin_character_is_read_only(apply_review1, review1_changes, review1_disk):
    request = review1_changes[2]
    request["characterId"] = "C00"
    before = review1_disk()
    with pytest.raises(ServiceError) as caught:
        apply_review1(request)
    assert caught.value.issues[0].code == "read_only_builtin"
    assert caught.value.status_code == 403
    assert review1_disk() == before


@pytest.mark.parametrize(
    "field,value,code",
    [("appearance", "【待人工补充】", "placeholder"), ("role", "extra", "reserved_role")],
)
def test_character_business_problems_remain_saveable(
    staged_store, source, config, apply_review1, review1_changes, field, value, code
):
    request = review1_changes[2]
    request["values"][field] = value
    apply_review1(request)
    assert getattr(staged_store.read(BIBLE_DRAFT, BibleDraft).characters[0], field) == value
    assert code in {i.code for i in recheck_review1(staged_store, source, config)[1]}


@pytest.mark.parametrize(
    ("index", "key", "collection", "id_field"),
    [
        (0, chapter_key(1), "plot_points", "plot_point_id"),
        (1, chapter_key(1), "plot_points", "plot_point_id"),
        (2, BIBLE_DRAFT, "characters", "character_id"),
        (3, BIBLE_DRAFT, "locations", "location_id"),
        (4, PLAN_DRAFT, "episodes", "episode_id"),
        (5, PLAN_DRAFT, "decisions", "plot_point_id"),
    ],
)
def test_ambiguous_target_is_rejected(
    staged_store,
    apply_review1,
    review1_changes,
    review1_disk,
    edit_json,
    index,
    key,
    collection,
    id_field,
):
    request = review1_changes[index]
    if index == 0:
        request["plotPointId"] = "P01-02"
    target_id = (
        request.get("plotPointId")
        or request.get("characterId")
        or request.get("locationId")
        or request.get("episodeId")
    )

    def duplicate(data):
        data[collection].append(
            next(item.copy() for item in data[collection] if item[id_field] == target_id)
        )

    edit_json(staged_store, key, duplicate)
    before = review1_disk()
    with pytest.raises(ServiceError) as caught:
        apply_review1(request)
    assert caught.value.issues[0].code == "review1_target_ambiguous"
    assert review1_disk() == before


@pytest.mark.parametrize("index", [0, 1, 5])
def test_duplicate_point_in_other_chapter_is_ambiguous(
    staged_store, apply_review1, review1_changes, review1_disk, edit_json, index
):
    request = review1_changes[index]
    request["plotPointId"] = "P01-02"
    edit_json(
        staged_store, chapter_key(2), lambda d: d["plot_points"][0].update(plot_point_id="P01-02")
    )
    before = review1_disk()
    with pytest.raises(ServiceError) as caught:
        apply_review1(request)
    assert caught.value.issues[0].code == "review1_target_ambiguous"
    assert review1_disk() == before


@pytest.mark.parametrize("bad", ["{损坏", '{"format_version":"0.1"}'])
def test_unreadable_target_is_not_overwritten(
    staged_store, apply_review1, review1_changes, review1_disk, bad
):
    staged_store.path(BIBLE_DRAFT).write_text(bad, encoding="utf-8")
    before = review1_disk()
    with pytest.raises(ArtifactError):
        apply_review1(review1_changes[2])
    assert review1_disk() == before
