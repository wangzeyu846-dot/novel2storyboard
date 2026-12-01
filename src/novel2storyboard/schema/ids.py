"""编号生成（设计文档 5.1）。

所有编号都由程序生成，不让模型生成；编号创建后不再改变，顺序由单独的 order 字段表示。
这样插入或删除镜头时，其他镜头的编号不用重排，人工修改和局部重新生成才能可靠地找到同一个镜头。

各类编号的前缀：
    剧集 "E"            → E01
    场次 "{剧集编号}-S"  → E01-S03
    镜头 "{场次编号}-K"  → E01-S03-K05
    角色 "C"            → C01
    场景 "L"            → L01
"""

import re
from collections.abc import Iterable


def make_id(prefix: str, seq: int, width: int = 2) -> str:
    """拼出一个编号，序号不足 width 位时前面补 0。"""
    if seq < 1:
        raise ValueError(f"序号必须从 1 开始，当前为 {seq}")
    return f"{prefix}{seq:0{width}d}"


def next_seq_id(prefix: str, existing: Iterable[str], width: int = 2) -> str:
    """生成下一个可用编号：取已有编号中最大的序号加 1。

    用“最大序号加 1”而不是“数量加 1”，是为了删除中间的条目后，新编号不会和现存编号冲突。
    局限：如果删掉的恰好是序号最大的那一条，新编号会和它相同。要做到“用过的编号永不复用”，
    需要把“曾用过的最大序号”存下来，这属于待定的设计问题（见 docs/devlog.md）。
    只认“前缀 + 纯数字”的编号，其他编号（比如别的场次的镜头）一律忽略。
    """
    pattern = re.compile(re.escape(prefix) + r"(\d+)")
    used = [int(m.group(1)) for m in map(pattern.fullmatch, existing) if m]
    return make_id(prefix, max(used, default=0) + 1, width)
