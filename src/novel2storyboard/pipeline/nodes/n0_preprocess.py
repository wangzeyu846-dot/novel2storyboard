"""N0 预处理：给原文切章、切段、编号（设计文档 6.1）。不调用模型。

后面所有节点都通过“第几章第几段”来引用原文，所以编号必须由程序统一打上，
模型只引用编号，不自己数段落。
"""

import re
from typing import Literal

from pydantic import Field

from novel2storyboard.schema.common import StrictModel

# 章节号按出现顺序分配，不取标题里的数字，所以“楔子”“序章”也会得到正常的章节号
_HEADING = re.compile(
    r"(第[0-9零〇一二三四五六七八九十百千两]+[章回节卷]|序章|楔子|引子|尾声|番外)"
)
_MAX_HEADING_CHARS = 30  # 更长的行即使以“第一章”开头，也当作正文
_LEADING_TITLE = "（开头）"


class SourceError(Exception):
    """原文有问题。信息为中文。"""


class Paragraph(StrictModel):
    index: int = Field(ge=1)
    text: str


class Chapter(StrictModel):
    chapter: int = Field(ge=1)
    title: str
    paragraphs: list[Paragraph] = Field(min_length=1)

    def char_count(self) -> int:
        return sum(len(p.text) for p in self.paragraphs)


class Source(StrictModel):
    format_version: Literal["0.1"] = "0.1"
    chapters: list[Chapter] = Field(min_length=1)

    def chapter(self, number: int) -> Chapter:
        return next(c for c in self.chapters if c.chapter == number)

    def source_index(self) -> dict[int, int]:
        """章节号 → 该章的段落总数。分镜的跨对象校验要用。"""
        return {c.chapter: len(c.paragraphs) for c in self.chapters}

    def _slice(self, chapter: int, start: int, end: int) -> list[Paragraph]:
        return [p for p in self.chapter(chapter).paragraphs if start <= p.index <= end]

    def text_of(self, chapter: int, start: int, end: int) -> str:
        """某章第 start 到 end 段的文字，每段一行，行首带段落号。"""
        return "\n".join(f"[{p.index}] {p.text}" for p in self._slice(chapter, start, end))

    def char_count(self, chapter: int, start: int, end: int) -> int:
        return sum(len(p.text) for p in self._slice(chapter, start, end))


def _is_heading(line: str) -> bool:
    return len(line) <= _MAX_HEADING_CHARS and _HEADING.match(line) is not None


def preprocess(text: str) -> Source:
    """切章、切段、编号。每个非空行是一段；没有正文的章会被丢弃。"""
    groups: list[tuple[str, list[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()  # 全角空格也属于空白，会一并去掉
        if not line:
            continue
        if _is_heading(line):
            groups.append((line, []))
        elif groups:
            groups[-1][1].append(line)
        else:
            groups.append((_LEADING_TITLE, [line]))

    with_body = [(title, lines) for title, lines in groups if lines]
    if not with_body:
        raise SourceError("原文里没有找到正文：文件是空的，或者只有章节标题")
    if len(with_body) == 1 and with_body[0][0] == _LEADING_TITLE:
        with_body = [("第 1 章", with_body[0][1])]  # 全文没有任何章节标题

    chapters = [
        Chapter(
            chapter=number,
            title=title,
            paragraphs=[Paragraph(index=i, text=line) for i, line in enumerate(lines, start=1)],
        )
        for number, (title, lines) in enumerate(with_body, start=1)
    ]
    return Source(chapters=chapters)


def describe(source: Source) -> str:
    """给命令行打印的切章结果，让作者一眼看出切得对不对。"""
    lines = [f"共 {len(source.chapters)} 章："]
    lines += [
        f"  第 {c.chapter} 章｜{c.title}｜{len(c.paragraphs)} 段｜{c.char_count()} 字"
        for c in source.chapters
    ]
    return "\n".join(lines)
