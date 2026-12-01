"""把 Markdown 转成受限文字树；专用解析器不能输出 HTML 或链接属性。"""

from typing import Any

from markdown_it import MarkdownIt
from markdown_it.common.utils import mdTrim
from markdown_it.rules_block.state_block import StateBlock
from markdown_it.rules_block.table import escapedSplit, getLine, table
from markdown_it.rules_inline.state_inline import StateInline
from markdown_it.token import Token
from pydantic import TypeAdapter, ValidationError

from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.report_models import ReportBlock

REPORT_BYTES = 1024 * 1024
_BLOCKS = TypeAdapter(list[ReportBlock])


def invalid_report() -> ServiceError:
    return ServiceError(
        409, "report_invalid", "report", "评测报告内容无法完整解析，请检查报告资源。"
    )


def oversized_report() -> ServiceError:
    return ServiceError(413, "report_too_large", "report", "评测报告超过 1 MiB，无法安全显示。")


def _complex() -> ServiceError:
    return ServiceError(413, "report_too_complex", "report", "评测报告内容层级或节点数超出限制。")


class _NoHTML:
    def __init__(self, parser: MarkdownIt):
        pass

    def render(self, *args: Any, **kwargs: Any) -> str:
        raise invalid_report()

    def renderInline(self, *args: Any, **kwargs: Any) -> str:
        raise invalid_report()


def _checked_table(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    first = len(state.tokens)
    matched = table(state, start, end, silent)
    if not matched or silent:
        return matched
    emitted = state.tokens[first:]
    width = sum(token.type == "th_open" for token in emitted)
    for token in emitted:
        if token.type != "tr_open" or token.map is None or token.map[0] == start:
            continue
        # 原规则会截掉多余单元格；复用其分格语义和实际行范围，不重新猜管道或嵌套。
        cells = escapedSplit(mdTrim(getLine(state, token.map[0])))
        if cells and cells[0] == "":
            cells.pop(0)
        if cells and cells[-1] == "":
            cells.pop()
        if len(cells) > width:
            raise invalid_report()
    return True


def _parser() -> MarkdownIt:
    parser = MarkdownIt(
        "commonmark",
        {"html": False, "linkify": False, "typographer": False, "maxNesting": 128},
        renderer_cls=_NoHTML,
    ).enable(["table", "strikethrough"])
    parser.block.ruler.at("table", _checked_table, {"alt": ["paragraph", "reference"]})
    # 只为识别并丢弃目的地址；否则危险协议会退回原文，暴露隐藏的文件路径。
    # 此实例禁止渲染 HTML，所有协议都只能留下可见标签。
    parser.validateLink = lambda _: True
    tokenize = parser.block.tokenize

    def bounded(state: StateBlock, start: int, end: int) -> None:
        # 原库超限时会静默跳过正文。列表项多占一级 token，64 足以覆盖 32 层合同树。
        if state.level >= 64:
            raise _complex()
        tokenize(state, start, end)

    parser.block.tokenize = bounded
    inline_tokenize = parser.inline.tokenize
    inline_skip = parser.inline.skipToken
    active_inline = 0

    def bounded_inline(state: StateInline) -> None:
        nonlocal active_inline
        # 图片替代文字会建立新的 state，另计调用深度才能限制这种嵌套。
        if state.level >= 64 or active_inline >= 64:
            raise _complex()
        active_inline += 1
        try:
            inline_tokenize(state)
        finally:
            active_inline -= 1

    def bounded_skip(state: StateInline) -> None:
        # 链接标签的试探解析也会达上限；不能退回带隐藏目的地址的原始字符串。
        if state.level >= 64:
            raise _complex()
        inline_skip(state)

    parser.inline.tokenize = bounded_inline
    parser.inline.skipToken = bounded_skip
    return parser


class _Cursor:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.index = 0

    @property
    def kind(self) -> str:
        return self.tokens[self.index].type if self.index < len(self.tokens) else ""

    def take(self, expected: str | None = None) -> Token:
        if not self.kind or (expected is not None and self.kind != expected):
            raise invalid_report()
        token = self.tokens[self.index]
        self.index += 1
        return token


class _Tree:
    def __init__(self):
        self.count = 0

    def node(self, kind: str, depth: int, **values: Any) -> dict[str, Any]:
        self.count += 1
        if depth > 32 or self.count > 50_000:
            raise _complex()
        return {"kind": kind, **values}

    def inline(self, cursor: _Cursor, depth: int, end: str = "") -> list[dict]:
        result = []
        spans = {"strong_open": "strong", "em_open": "emphasis", "s_open": "strike"}
        while cursor.kind and cursor.kind != end:
            token = cursor.take()
            kind = token.type
            if kind in {"text", "code_inline", "html_inline"}:
                if token.content:
                    result.append(
                        self.node(
                            "code" if kind == "code_inline" else "text", depth, text=token.content
                        )
                    )
            elif kind in {"softbreak", "hardbreak"}:
                result.append(self.node("break", depth))
            elif kind in spans:
                node = self.node(spans[kind], depth)
                node["children"] = self.inline(cursor, depth + 1, kind.replace("_open", "_close"))
                result.append(node)
            elif kind == "link_open":
                label = self.inline(cursor, depth, "link_close")
                result.extend(label or [self.node("text", depth, text="链接")])
            elif kind == "image":
                result.extend(self.inline(_Cursor(token.children or []), depth))
            else:
                raise invalid_report()
        if end:
            cursor.take(end)
        return result

    def blocks(self, cursor: _Cursor, depth: int = 1, end: str = "") -> list[dict]:
        result = []
        while cursor.kind and cursor.kind != end:
            token = cursor.take()
            kind = token.type
            if kind in {"paragraph_open", "heading_open"}:
                node = self.node("heading" if kind == "heading_open" else "paragraph", depth)
                if kind == "heading_open":
                    node["level"] = int(token.tag[1:])
                children = cursor.take("inline").children or []
                node["content"] = self.inline(_Cursor(children), depth + 1)
                cursor.take(kind.replace("_open", "_close"))
            elif kind == "blockquote_open":
                node = self.node("quote", depth)
                node["children"] = self.blocks(cursor, depth + 1, "blockquote_close")
            elif kind in {"bullet_list_open", "ordered_list_open"}:
                start = token.attrGet("start")
                node = self.node(
                    "list",
                    depth,
                    ordered=kind == "ordered_list_open",
                    start=1 if start is None else int(start),
                    items=[],
                )
                while cursor.kind == "list_item_open":
                    cursor.take()
                    node["items"].append(self.blocks(cursor, depth + 1, "list_item_close"))
                cursor.take(kind.replace("_open", "_close"))
            elif kind == "table_open":
                node = self.table(cursor, depth)
            elif kind in {"fence", "code_block", "html_block"}:
                node = self.node("code" if kind != "html_block" else "paragraph", depth)
                if kind == "html_block":
                    node["content"] = [self.node("text", depth + 1, text=token.content)]
                else:
                    node["text"] = token.content
            elif kind == "hr":
                node = self.node("rule", depth)
            else:
                raise invalid_report()
            result.append(node)
        if end:
            cursor.take(end)
        return result

    def table(self, cursor: _Cursor, depth: int) -> dict:
        node = self.node("table", depth, header=[], rows=[])
        for section in ("thead", "tbody"):
            if cursor.kind != f"{section}_open":
                continue
            cursor.take()
            while cursor.kind == "tr_open":
                cursor.take()
                cells = []
                tag = "th" if section == "thead" else "td"
                while cursor.kind == f"{tag}_open":
                    cursor.take()
                    cells.append(
                        self.inline(_Cursor(cursor.take("inline").children or []), depth + 1)
                    )
                    cursor.take(f"{tag}_close")
                cursor.take("tr_close")
                if section == "thead":
                    node["header"] = cells
                else:
                    node["rows"].append(cells)
            cursor.take(f"{section}_close")
        cursor.take("table_close")
        return node


def parse_report(text: str) -> list[ReportBlock]:
    try:
        if len(text.encode("utf-8")) > REPORT_BYTES:
            raise oversized_report()
        if not text.strip() or "\0" in text:
            raise invalid_report()
        tree = _Tree().blocks(_Cursor(_parser().parse(text)))
        if not tree:
            raise invalid_report()
        return _BLOCKS.validate_python(tree)
    except RecursionError:
        raise _complex() from None
    except (UnicodeError, ValueError, TypeError, ValidationError):
        raise invalid_report() from None
