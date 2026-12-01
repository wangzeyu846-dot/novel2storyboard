"""审核写请求只表达传输合同，不能提前执行保存或替代核心业务检查。"""

import copy

import pytest
from pydantic import TypeAdapter, ValidationError

from novel2storyboard.server.dto import Issue


def change_adapter():
    from novel2storyboard.server.review1_models import Review1Change

    return TypeAdapter(Review1Change)


def test_review1_change_union_matches_contract(review1_changes):
    adapter = change_adapter()
    for payload in review1_changes:
        parsed = adapter.validate_python(payload)
        assert parsed.model_dump(mode="json", exclude_unset=True) == payload
        with pytest.raises(ValidationError):
            adapter.validate_python({**payload, "filePath": "/private/虚构作品"})
    payload = review1_changes[-1]
    omitted = adapter.validate_python(payload)
    explicit = adapter.validate_python({**payload, "reason": None})
    assert "reason" not in omitted.model_fields_set
    assert "reason" in explicit.model_fields_set
    assert explicit.model_dump()["reason"] is None
    assert adapter.validate_python({**payload, "reason": "作者保留此段"}).reason == "作者保留此段"


@pytest.mark.parametrize(
    "index,changes",
    [
        (0, {"importance": "unknown"}),
        (0, {"paragraphs": [1, 2, 3]}),
        (2, {"appearanceBasis": "unknown"}),
        (2, {"characterId": "C99"}),
        (3, {"descriptionBasis": "unknown"}),
        (4, {"episodeId": "E99"}),
    ],
)
def test_review1_values_reject_invalid_shape_and_hidden_fields(review1_changes, index, changes):
    payload = copy.deepcopy(review1_changes[index])
    payload["values"].update(changes)
    with pytest.raises(ValidationError):
        change_adapter().validate_python(payload)


def test_review1_request_does_not_duplicate_business_validation(review1_changes):
    adapter = change_adapter()
    point = copy.deepcopy(review1_changes[0])
    point["values"].update(summary="【待人工补充】", paragraphs=[999, 1])
    assert adapter.validate_python(point).values.paragraphs == (999, 1)
    character = copy.deepcopy(review1_changes[2])
    character["values"]["role"] = "extra"
    assert adapter.validate_python(character).values.role == "extra"
    decision = {**review1_changes[-1], "decision": "merge", "mergedInto": "不存在的点"}
    assert adapter.validate_python(decision).merged_into == "不存在的点"


def test_review1_target_is_optional_but_explicit_null_survives():
    old = {"code": "storage_error", "where": "review1", "message": "无法保存。"}
    assert Issue.model_validate(old).model_dump() == old
    assert Issue.model_validate({**old, "target": None}).model_dump() == {**old, "target": None}
    target = {"section": "characters", "characterId": "C01", "field": "defaultOutfit"}
    parsed = Issue.model_validate({**old, "target": target})
    assert parsed.model_dump()["target"] == target
    assert parsed.model_dump(by_alias=False)["target"]["character_id"] == "C01"
    for bad in (
        {"section": "characters", "episodeId": "E01"},
        {"section": "characters", "characterId": "C01", "field": "default_outfit"},
        {"section": "characters", "characterId": "C01", "field": "../../私有文件"},
        {"section": "files", "path": "/private/secret"},
    ):
        with pytest.raises(ValidationError):
            Issue.model_validate({**old, "target": bad})
