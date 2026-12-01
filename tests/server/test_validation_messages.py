"""限制值只来自 Schema 上下文的数值白名单，不展示输入或异常原文。"""

from typing import Annotated

import pytest
from pydantic import Field, ValidationError, create_model

from novel2storyboard.server.dto import DTO
from novel2storyboard.server.errors import issues_from_details, validation_issues
from novel2storyboard.server.models import AdaptationParameters


@pytest.mark.parametrize(
    "annotation,value,kind,message",
    [
        (
            Annotated[str, Field(max_length=7)],
            "不应回显的作者原文",
            "string_too_long",
            "请缩短内容，最多 7 个字。",
        ),
        (Annotated[str, Field(min_length=1)], "", "string_too_short", "不能为空，请填写内容。"),
        (Annotated[str, Field(min_length=3)], "短", "string_too_short", "请至少填写 3 个字。"),
        (
            Annotated[list[str], Field(max_length=2)],
            ["甲", "乙", "丙"],
            "too_long",
            "请减少数量，最多 2 项。",
        ),
        (Annotated[list[str], Field(min_length=2)], [], "too_short", "至少需要 2 项，请补充。"),
        (Annotated[float, Field(ge=1)], 0.5, "greater_than_equal", "请输入不小于 1 的数值。"),
        (Annotated[float, Field(le=2.5)], 9.5, "less_than_equal", "请输入不大于 2.5 的数值。"),
        (Annotated[float, Field(lt=8)], 8, "less_than", "请输入小于 8 的数值。"),
        (
            Annotated[float, Field(le=1.2345678901234567)],
            2,
            "less_than_equal",
            "请输入不大于 1.2345678901234567 的数值。",
        ),
    ],
)
def test_real_schema_limits_survive_dto_and_http_error_paths(annotation, value, kind, message):
    model = create_model("ConstrainedDTO", __base__=DTO, author_value=(annotation, ...))
    with pytest.raises(ValidationError) as caught:
        model.model_validate({"authorValue": value})
    details = caught.value.errors()
    assert details[0]["type"] == kind
    # DTO 必须保留约束上下文；HTTP 错误详情虽含输入，也只能选择固定限制值。
    for issues in (validation_issues(caught.value), issues_from_details(details)):
        assert len(issues) == 1
        assert issues[0].model_dump() == {
            "code": "invalid_parameter",
            "where": "authorValue",
            "message": message,
        }
        assert "不应回显的作者原文" not in issues[0].model_dump_json()


class UnprintableContext:
    def __str__(self) -> str:
        raise AssertionError("不得格式化未知上下文或作者输入")


@pytest.mark.parametrize(
    "kind,key,bad",
    [
        ("string_too_long", "max_length", "私密输入"),
        ("string_too_short", "min_length", True),
        ("too_long", "max_length", 2.5),
        ("too_short", "min_length", -1),
        ("greater_than_equal", "ge", float("nan")),
        ("less_than_equal", "le", float("inf")),
        ("less_than", "lt", UnprintableContext()),
    ],
)
def test_invalid_constraint_context_uses_safe_fallback(kind, key, bad):
    details = [
        {
            "type": kind,
            "loc": ("body", "value"),
            "ctx": {key: bad},
            "input": UnprintableContext(),
            "msg": "私密异常与英文字段 value",
        }
    ]
    assert issues_from_details(details)[0].message == "此字段格式不正确，请检查后重试。"


@pytest.mark.parametrize("context", [None, {}, "私密输入", {"other": 7}])
def test_missing_constraint_context_does_not_invent_limits(context):
    assert (
        issues_from_details(
            [
                {
                    "type": "string_too_long",
                    "loc": ("value",),
                    "ctx": context,
                }
            ]
        )[0].message
        == "此字段格式不正确，请检查后重试。"
    )


def test_only_matching_numeric_constraint_is_public():
    issue = issues_from_details(
        [
            {
                "type": "too_long",
                "loc": ("body", "items"),
                "ctx": {
                    "max_length": 2,
                    "actual_length": 937,
                    "field_type": "私密类型",
                    "error": UnprintableContext(),
                },
                "input": ["私密输入"],
                "msg": "私密异常",
            }
        ]
    )[0]
    assert issue.model_dump() == {
        "code": "invalid_parameter",
        "where": "items",
        "message": "请减少数量，最多 2 项。",
    }


@pytest.mark.parametrize(
    "values,message",
    [
        ({"maxCostPerRun": 0}, "请输入大于零的数值。"),
        ({"shots": [0, 5]}, "请输入大于零的数值。"),
        ({"durationSec": [90, 60]}, "最小值不能大于最大值。"),
        ({"shots": [1.5, 5]}, "请输入整数。"),
        ({"aspectRatio": "未知输入"}, "请选择支持的选项。"),
    ],
)
def test_m1_existing_messages_remain_exact(values, message):
    with pytest.raises(ValidationError) as caught:
        AdaptationParameters.model_validate(values)
    assert validation_issues(caught.value)[0].message == message


def test_m1_tuple_length_reports_fixed_item_limit():
    with pytest.raises(ValidationError) as caught:
        AdaptationParameters.model_validate({"shots": [1, 2, 3]})
    assert validation_issues(caught.value)[0].message == "请减少数量，最多 2 项。"
