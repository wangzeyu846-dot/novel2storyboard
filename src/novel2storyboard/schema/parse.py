"""把一段 JSON 文本解析成指定的数据模型，并把格式错误翻译成中文的问题列表。

问题列表有两个用途：反馈给大模型让它自己修复；降级时写进镜头的 issues 给作者看。
所以每条问题都要说清“哪里错了、应该是什么”，尤其是选项填错时要列出全部合法值。
"""

import json
import re
import types
from collections.abc import Callable
from typing import Any, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError

from novel2storyboard.schema.common import ValidationIssue
from novel2storyboard.schema.episode import EpisodeDocument

_ONLY_JSON_HINT = "请只输出 JSON 本身，不要加代码围栏或解释文字"


def parse_json_as[T: BaseModel](
    model_cls: type[T], text: str
) -> tuple[T | None, list[ValidationIssue]]:
    """把文本解析成 model_cls。成功返回 (对象, [])；失败返回 (None, 问题列表)。"""
    try:
        data = json.loads(strip_code_fence(text))
    except json.JSONDecodeError as exc:
        message = (
            f"不是合法的 JSON：第 {exc.lineno} 行第 {exc.colno} 列附近有语法错误。{_ONLY_JSON_HINT}"
        )
        return None, [ValidationIssue("invalid_json", "", message)]
    except (ValueError, RecursionError):
        # 大模型“复读”故障的典型产物：几千位的数字、几万层的括号。必须接住，流程不能中断
        message = "不是合法的 JSON：出现了位数过多的数字，或者括号嵌套层数过多"
        return None, [ValidationIssue("invalid_json", "", message)]
    try:
        return model_cls.model_validate(data), []
    except ValidationError as exc:
        return None, validation_error_issues(exc, model_cls)


def validation_error_issues(
    error: ValidationError, model_cls: type[BaseModel]
) -> list[ValidationIssue]:
    """内存模型校验与 JSON 解析共用相同的问题码、位置和中文提示。"""
    return [_to_issue(item, model_cls) for item in error.errors()]


def parse_episode_json(text: str) -> tuple[EpisodeDocument | None, list[ValidationIssue]]:
    """解析一份分镜文件。"""
    return parse_json_as(EpisodeDocument, text)


def strip_code_fence(text: str) -> str:
    """模型常用 ```json … ``` 把输出包起来，这里剥掉一层。"""
    stripped = text.strip()
    if not (stripped.startswith("```") and stripped.endswith("```")):
        return text
    lines = stripped.splitlines()
    return "\n".join(lines[1:-1]) if len(lines) >= 3 else text


def _to_issue(error: dict[str, Any], model_cls: type[BaseModel]) -> ValidationIssue:
    where = _format_path(error["loc"])
    if error["type"] == "string_too_short":
        return ValidationIssue("invalid_value", where, _describe_empty(model_cls, error["loc"]))
    code, describe = _TRANSLATIONS.get(error["type"], ("invalid_value", _describe_other))
    return ValidationIssue(code, where, describe(error, where))


def _format_path(loc: tuple[str | int, ...]) -> str:
    """('episode', 'scenes', 0, 'shots') → 'episode.scenes[0].shots'"""
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path += f".{part}" if path else part
    return path


def _show(value: Any) -> str:
    """按 JSON 的写法显示模型实际填的值（null、true、双引号），过长时截断。"""
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= 50 else text[:50] + "…"


def _describe_empty(model_cls: type[BaseModel], loc: tuple[str | int, ...]) -> str:
    accepts_none = _accepts_none(model_cls, loc)
    if accepts_none:
        # 只说“不能为空”会诱导模型给可选字段编造内容，所以把另一条出路也说清楚
        return "不能为空字符串；如果这一项确实没有内容，请填 null 或删除这个字段，不要编造"
    if accepts_none is False:
        # 必填项不能建议填 null：模型照做后会因为类型不对再被退回，白白耗光重试次数（devlog #21）
        return "不能为空字符串：这是必填项，不能填 null，也不能删除，请填写具体内容"
    return "不能为空字符串，请填写具体内容"


def _accepts_none(model_cls: type[BaseModel], loc: tuple[str | int, ...]) -> bool | None:
    """沿着报错位置在数据模型里找到这个字段，看它是否允许填 null。找不到时返回 None。"""
    annotation: Any = model_cls
    for part in loc:
        annotation = _without_none(annotation)
        if isinstance(part, int):
            args = get_args(annotation)
            if not args:
                return None
            annotation = args[0]  # list[X]、tuple[X, ...] 的元素类型
        elif isinstance(annotation, type) and issubclass(annotation, BaseModel):
            field = annotation.model_fields.get(part)
            if field is None:
                return None
            annotation = field.annotation
        else:
            return None
    return _is_optional(annotation)


def _is_optional(annotation: Any) -> bool:
    return get_origin(annotation) in (Union, types.UnionType) and type(None) in get_args(annotation)


def _without_none(annotation: Any) -> Any:
    """X | None → X，方便继续往下找。"""
    if _is_optional(annotation):
        rest = [a for a in get_args(annotation) if a is not type(None)]
        return rest[0] if len(rest) == 1 else annotation
    return annotation


def _describe_missing(error: dict[str, Any], where: str) -> str:
    last = error["loc"][-1]
    if isinstance(last, int):
        return f"缺少第 {last + 1} 项"
    return f"缺少必填字段 {last}"


def _describe_unknown(error: dict[str, Any], where: str) -> str:
    return f"出现了格式中没有定义的字段 {error['loc'][-1]}，请删除"


def _describe_choice(error: dict[str, Any], where: str) -> str:
    # 合法值取自 Pydantic 根据选项类生成的说明，不在这里另写一份
    valid = re.findall(r"'([^']*)'", str(error["ctx"]["expected"]))
    # 合法值都是文字，带上引号显示：模型把 "0.1" 写成数字 0.1 时才看得出差别
    choices = "、".join(f'"{value}"' for value in valid)
    return f"{_show(error['input'])} 不是合法选项，可选值：{choices}"


def _describe_custom(error: dict[str, Any], where: str) -> str:
    # 数据模型里自定义规则抛出的错误，本身就是中文
    return str(error["ctx"]["error"])


# Pydantic 类型错误的名称前缀 → 中文说法，比如 int_parsing、list_type
_TYPE_NAMES = {
    "int": "整数",
    "float": "数字",
    "string": "文字",
    "bool": "true 或 false",
    "list": "列表（方括号包起来的多项）",
    "tuple": "列表（方括号包起来的多项）",
    "model": "对象（花括号包起来的一组字段）",
    "dict": "对象（花括号包起来的一组字段）",
}


def _describe_other(error: dict[str, Any], where: str) -> str:
    error_type: str = error["type"]
    kind = error_type.split("_")[0]
    is_type_error = error_type.endswith(("_type", "_parsing")) or error_type == "int_from_float"
    if is_type_error and kind in _TYPE_NAMES:
        return f"类型不对：这里应该填 {_TYPE_NAMES[kind]}，实际填的是 {_show(error['input'])}"
    # 兜底：没有专门翻译的错误类型，保留 Pydantic 的原始说明
    return f"字段 {where or '（顶层）'} 的值不合法：{error['msg']}"


def _from_ctx(template: str) -> Callable[[dict[str, Any], str], str]:
    """用报错里附带的限制值（比如最大长度）填充中文模板。"""

    def describe(error: dict[str, Any], where: str) -> str:
        values = {k: f"{v:g}" if isinstance(v, float) else v for k, v in error["ctx"].items()}
        return template.format(**values)

    return describe


def _describe_too_long(error: dict[str, Any], where: str) -> str:
    """写出现在多长、要删多少。

    只说“不能超过 100 个字”时，模型常常数不准自己写了多少，把超长的内容原样交回来，
    白白用掉重试次数（devlog #45：网文分集计划三次重试都没改的梗概）。
    """
    limit = error["ctx"]["max_length"]
    actual = len(error["input"]) if isinstance(error.get("input"), str) else None
    if actual is None:
        return f"长度不能超过 {limit} 个字"
    return f"长度不能超过 {limit} 个字，现在是 {actual} 个字，请至少删掉 {actual - limit} 个字"


# Pydantic 的错误类型 → (我们的问题类型, 中文说明的生成方式)
_TRANSLATIONS: dict[str, tuple[str, Callable[[dict[str, Any], str], str]]] = {
    "missing": ("missing_field", _describe_missing),
    "extra_forbidden": ("unknown_field", _describe_unknown),
    "enum": ("invalid_choice", _describe_choice),
    "literal_error": ("invalid_choice", _describe_choice),
    "value_error": ("invalid_value", _describe_custom),
    "finite_number": ("invalid_value", lambda error, where: "必须是有限的数字，不能是无穷大"),
    "string_too_long": ("invalid_value", _describe_too_long),
    "too_short": ("invalid_value", _from_ctx("至少需要 {min_length} 项")),
    "too_long": ("invalid_value", _from_ctx("最多只能有 {max_length} 项")),
    "greater_than": ("invalid_value", _from_ctx("必须大于 {gt}")),
    "greater_than_equal": ("invalid_value", _from_ctx("必须大于或等于 {ge}")),
    "less_than": ("invalid_value", _from_ctx("必须小于 {lt}")),
    "less_than_equal": ("invalid_value", _from_ctx("必须小于或等于 {le}")),
}
