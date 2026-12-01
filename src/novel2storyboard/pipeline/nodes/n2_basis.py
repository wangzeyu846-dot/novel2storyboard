"""设定库草稿里标“原文”的字段，由程序逐句核对出处（ADR-027，程序修补同 ADR-022）。

评测校准发现，设定库把编造的特征也标成“原文”：两部作品标“原文”的 27 个字段里 26 个夹带了
原文里找不到的特征（唐小满的“酒窝、身高一米六”，阿Q的“30 岁、蓝布腰带”），Prompt 第 2 版
已要求从严标注也没管住。依据只给作者看（正式设定库里没有这个字段），标错会让作者漏看编造的
内容。所以由程序把字段拆成小句逐句找出处，有一句找不到就改标“推断”，并列出是哪几句。

找出处的三条路：
1. 章节理解给这个角色或地点摘录的原文：一半以上的字能对上就算（允许“黑色的长直发”整理成
   “黑色长直发”）；
2. 全文里原样出现：章节理解的摘录常常不全（阿Q的“癞疮疤”原文有、摘录里没有）。至少 3 个字，
   两个字的词在长篇里容易碰巧出现；
3. 提到这个名字的段落（前后各多看一段）里，连续 3 个字以上的片段能对上一半：原文换了说法
   （“头皮上，颇有几处……癞疮疤”整理成“头皮上有癞疮疤”）。只认 3 个字以上的片段，否则
   “头发稀疏”“破旧短衫”这类编造的说法在几万字里也能碰巧拼出一半。
仍然按字面比对，原文换说法换得多的（“瘦伶仃”和“可见肋骨”）会被当成找不到，所以提示里写明
“也可能是原文换了说法”。这是保守的方向：只会让作者多看几处，不会把编造的标成原文。
只用到对象的字段，免得和 n2_bible 互相导入。
"""

import re
from difflib import SequenceMatcher
from types import SimpleNamespace
from typing import Any

_CLAUSE = re.compile(r"[，、；。,;（）()]")
_MIN_FULL_TEXT = 3
CHECKED_FIELDS = {
    "appearance": ("appearance_basis", "外貌"),
    "default_outfit": ("outfit_basis", "服饰"),
    "description": ("description_basis", "环境"),
}


def _norm(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


def _covers_half(text: str, pool: str, min_block: int) -> bool:
    blocks = SequenceMatcher(None, text, pool, autojunk=False).get_matching_blocks()
    return 2 * sum(b.size for b in blocks if b.size >= min_block) >= len(text)


def _supported(clause: str, excerpts: str, full: str, nearby: str) -> bool:
    text = _norm(clause)
    if len(text) >= _MIN_FULL_TEXT and text in full:
        return True
    return _covers_half(text, excerpts, 2) or _covers_half(text, nearby, _MIN_FULL_TEXT)


def _unsupported(text: str, excerpts: str, full: str, nearby: str) -> list[str]:
    clauses = [c.strip() for c in _CLAUSE.split(text) if _norm(c)]
    return [c for c in clauses if not _supported(c, excerpts, full, nearby)]


def _nearby(names: set[str], paragraphs: list[str]) -> str:
    """提到这些名字的段落，前后各多带一段。"""
    hits = {i for i, p in enumerate(paragraphs) if any(n in p for n in names)}
    keep = sorted({j for i in hits for j in (i - 1, i, i + 1) if 0 <= j < len(paragraphs)})
    return _norm("".join(paragraphs[j] for j in keep))


def _excerpt_pools(ctx: Any) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    people: dict[str, list[str]] = {}
    places: dict[str, list[str]] = {}
    for u in ctx.understandings:
        for m in u.character_mentions:
            for name in (m.name, *m.aliases):
                people.setdefault(name, []).extend(m.appearance_quotes)
        for m in u.location_mentions:
            places.setdefault(m.name, []).extend(m.description_quotes)
    return people, places


class BasisIndex:
    """核对依据要用的几份材料：全文、各名字的摘录、合并名字组。一个设定库只需建一次。"""

    def __init__(self, ctx: Any, merged_names: Any = ()):
        self.paragraphs = [p.text for chapter in ctx.source.chapters for p in chapter.paragraphs]
        self.full = _norm("".join(self.paragraphs))
        self.people, self.places = _excerpt_pools(ctx)
        self.groups = [set(g.names) for g in merged_names]

    def names_of(self, card: Any) -> set[str]:
        names = {card.name, *card.aliases}
        for group in self.groups:  # 模型认为是同一个人的不同称呼，摘录也合在一起
            if names & group:
                names |= group
        return names

    def excerpts_of(self, card: Any, kind: str) -> list[str]:
        """这张卡对应的章节理解摘录（给界面“展开看原文摘录”用）。"""
        pool = self.people if kind == "characters" else self.places
        return [q for name in sorted(self.names_of(card)) for q in pool.get(name, [])]

    def unsupported(self, card: Any, field: str, kind: str) -> list[str]:
        names = self.names_of(card)
        excerpts = _norm("".join(self.excerpts_of(card, kind)))
        return _unsupported(
            getattr(card, field), excerpts, self.full, _nearby(names, self.paragraphs)
        )


def unsupported_clauses(
    card: Any, field: str, ctx: Any, merged_names: Any = (), index: BasisIndex | None = None
) -> list[str]:
    """卡片的某个字段里，在原文中找不到出处的小句。

    ctx 和 verify_basis 收到的一样（.understandings、.source）。merged_names 是草稿里的
    合并名字组（verify_basis 也靠它把不同称呼的摘录合在一起）；反复调用时可传入 index 免得重建。
    """
    index = index or BasisIndex(ctx, merged_names)
    kind = "locations" if field == "description" else "characters"
    return index.unsupported(card, field, kind)


def _check_card(card: Any, index: BasisIndex, kind: str) -> tuple[Any, list[str]]:
    update: dict[str, str] = {}
    notes: list[str] = []
    for field, (basis_field, label) in CHECKED_FIELDS.items():
        if getattr(card, basis_field, None) != "from_text":
            continue
        missing = index.unsupported(card, field, kind)
        if missing:
            update[basis_field] = type(getattr(card, basis_field))("inferred")  # 保持枚举类型
            notes.append(
                f"程序把“{card.name}·{label}”的依据从“原文”改成了“推断”："
                f"{'、'.join(missing)}，在原文里找不到相同或相近的说法"
                "（可能是编的，也可能是原文换了说法，请核对）"
            )
    return (card.model_copy(update=update) if update else card), notes


def verify_basis(reply: Any, ctx: Any) -> tuple[Any, list[str]]:
    index = BasisIndex(ctx, reply.merged_names)
    notes: list[str] = []
    checked: dict[str, list[Any]] = {}
    for kind in ("characters", "locations"):
        checked[kind] = []
        for card in getattr(reply, kind):
            card, card_notes = _check_card(card, index, kind)
            checked[kind].append(card)
            notes += card_notes
    if not notes:
        return reply, []
    return reply.model_copy(update=checked), notes


def verified(bible: Any, understandings: Any, source: Any) -> Any:
    """对照组用：它的设定库和情节点在同一次回复里，没有设定库节点的上下文（两组同口径）。"""
    return verify_basis(bible, SimpleNamespace(understandings=understandings, source=source))[0]
