"""剧本超长台词由程序在标点处拆句（ADR-022）。

超长的台词多半是原文原话：Prompt 要求“尽量保留原话”，又要求“每句不超过上限”，模型两头
为难，常常重试两次都不拆（devlog #60）。在标点处断开、原话一字不改，是确定能做好的事，
按开发原则 3 交给程序。没有标点可断的长句留给模型重试。

从 n4_script 拆出（保持单文件不超过 300 行）。这里只用到草稿对象的字段，不在运行时导入
n4_script，免得两个模块互相导入。
"""

import re
from typing import TYPE_CHECKING

from novel2storyboard.schema import count_speech_chars

if TYPE_CHECKING:
    from novel2storyboard.pipeline.nodes.n4_script import N4Context, ScriptReply

# 可以断开的位置：句末、逗号、分号、冒号、省略号、破折号；后引号和后括号跟着前一句走。
# 顿号不断：它连接的是并列的词，断开后念不顺。
_BREAKS = "，。！？；：…—,.!?;:"
_CLOSERS = "”’」』）)"
_CLAUSE = re.compile(rf"[^{_BREAKS}]*[{_BREAKS}]+[{_CLOSERS}]*|[^{_BREAKS}]+")


def split_text(text: str, limit: int) -> list[str] | None:
    """把一句话在标点处断成几段，每段要念的字数都不超过 limit；断不开时返回 None。"""
    if count_speech_chars(text) <= limit:
        return [text]
    clauses = _CLAUSE.findall(text)
    if "".join(clauses) != text:
        return None
    pieces: list[str] = []
    for clause in clauses:
        if pieces and count_speech_chars(pieces[-1] + clause) <= limit:
            pieces[-1] += clause
        elif not pieces or count_speech_chars(clause) > 0:
            pieces.append(clause)
        else:
            pieces[-1] += clause  # 只有标点的一段（比如多出来的后引号）并到前一段
    if any(count_speech_chars(piece) > limit for piece in pieces):
        return None
    return pieces


def split_long_lines(reply: "ScriptReply", ctx: "N4Context") -> tuple["ScriptReply", list[str]]:
    """把超长台词拆成连续的几行，说话人、情绪、对应的情节点都照抄；返回写给作者看的说明。"""
    limit = ctx.max_line_chars
    places: list[str] = []
    scenes = []
    for s, scene in enumerate(reply.scenes, start=1):
        lines = []
        for n, line in enumerate(scene.lines, start=1):
            pieces = None if line.type == "action" else split_text(line.text, limit)
            if pieces is None or len(pieces) == 1:
                lines.append(line)
                continue
            places.append(f"第 {s} 场第 {n} 行")
            lines += [line.model_copy(update={"text": piece}) for piece in pieces]
        scenes.append(scene.model_copy(update={"lines": lines}))
    if not places:
        return reply, []
    note = (
        f"程序把 {len(places)} 句超过 {limit} 字的台词在标点处拆成了多句，原话未改："
        + "、".join(places)
    )
    return reply.model_copy(update={"scenes": scenes}), [note]
