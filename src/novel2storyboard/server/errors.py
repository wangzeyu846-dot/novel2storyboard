"""参数校验只展示固定中文与 Schema 约束数值，不回传输入或异常原文。"""

import math

from pydantic import ValidationError

from novel2storyboard.server.dto import Issue, camel_field_path


class ServiceError(Exception):
    """只携带可公开的中文问题；底层异常不能直接传入 message。"""

    def __init__(self, status_code: int, code: str, where: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.issues = [Issue(code=code, where=where, message=message)]

    @classmethod
    def from_issues(cls, status_code: int, issues: list[Issue]) -> "ServiceError":
        first = issues[0]
        error = cls(status_code, first.code, first.where, first.message)
        error.issues = issues
        return error


_MESSAGES = {
    "missing": "请填写此字段。",
    "extra_forbidden": "请求包含不支持的字段。",
    "range_order": "最小值不能大于最大值。",
    "greater_than": "请输入大于零的数值。",
    "finite_number": "请输入有限数值。",
    "int_type": "请输入整数。",
    "int_parsing": "请输入整数。",
    "int_from_float": "请输入整数。",
    "float_type": "请输入数值。",
    "float_parsing": "请输入数值。",
    "enum": "请选择支持的选项。",
    "literal_error": "请选择支持的选项。",
    "union_tag_invalid": "请求类型不受支持。",
    "union_tag_not_found": "请填写请求类型。",
}

_CONSTRAINT_MESSAGES = {
    "string_too_long": ("max_length", "请缩短内容，最多 {limit} 个字。"),
    "string_too_short": ("min_length", "请至少填写 {limit} 个字。"),
    "too_long": ("max_length", "请减少数量，最多 {limit} 项。"),
    "too_short": ("min_length", "至少需要 {limit} 项，请补充。"),
    "greater_than_equal": ("ge", "请输入不小于 {limit} 的数值。"),
    "less_than_equal": ("le", "请输入不大于 {limit} 的数值。"),
    "less_than": ("lt", "请输入小于 {limit} 的数值。"),
}
_FALLBACK_MESSAGE = "此字段格式不正确，请检查后重试。"


def _message(item: dict) -> str:
    kind = item["type"]
    if kind not in _CONSTRAINT_MESSAGES:
        return _MESSAGES.get(kind, _FALLBACK_MESSAGE)
    key, template = _CONSTRAINT_MESSAGES[kind]
    context = item.get("ctx")
    limit = context.get(key) if type(context) is dict else None
    # 只选 Schema 的固定边界，不使用实际输入长度、类型名或自定义异常上下文。
    if key in ("min_length", "max_length"):
        valid = type(limit) is int and limit >= 0
    else:
        valid = type(limit) is int or (type(limit) is float and math.isfinite(limit))
    if not valid:
        return _FALLBACK_MESSAGE
    if kind == "string_too_short" and limit == 1:
        return "不能为空，请填写内容。"
    return template.format(limit=str(limit).removesuffix(".0"))


def validation_issues(error: ValidationError) -> list[Issue]:
    """仅供 DTO 校验错误使用；不适用于供应商异常或任意文件解析错误。"""
    return issues_from_details(
        error.errors(include_url=False, include_context=True, include_input=False)
    )


def issues_from_details(details: list[dict]) -> list[Issue]:
    """FastAPI 和 DTO 共用字段命名及固定中文提示，不回传异常文本。"""
    issues = []
    for item in details:
        # 多余字段的名称来自调用者，不能把它当可信字段位置回传。
        parts = () if item["type"] in ("extra_forbidden", "json_invalid") else item["loc"]
        if parts[:1] in (("body",), ("path",), ("query",)):
            parts = parts[1:]
        where = ".".join(str(part) for part in parts) or "request"
        issues.append(
            Issue(
                code="invalid_parameter",
                where=camel_field_path(where),
                message=_message(item),
            )
        )
    return issues
