"""设定库里标“原文”的字段，由程序逐句核对出处，找不到就改标“推断”（ADR-027）。"""

from novel2storyboard.pipeline.nodes.n2_basis import verify_basis
from novel2storyboard.pipeline.nodes.n2_bible import N2, Basis, BibleReply, N2Context


def _ctx(understandings, source):
    return N2Context(understandings, source)


def _reply(reply_data) -> BibleReply:
    return BibleReply.model_validate(reply_data("n2"))


def _card(reply: BibleReply, name: str):
    return next(c for c in reply.characters if c.name == name)


def test_field_found_in_excerpts_keeps_from_text(understandings, source, reply_data):
    # 林晚的外貌、服饰都能在章节理解的摘录里找到（“黑色的长直发”整理成“黑色长直发”也算）
    fixed, notes = verify_basis(_reply(reply_data), _ctx(understandings, source))
    lin = _card(fixed, "林晚")
    assert lin.appearance_basis == Basis.FROM_TEXT and lin.outfit_basis == Basis.FROM_TEXT
    assert not any("林晚" in n for n in notes)


def test_invented_clause_flips_field_to_inferred_and_lists_it(understandings, source, reply_data):
    reply = _reply(reply_data)
    lin = _card(reply, "林晚")
    lin.appearance = lin.appearance + "，身高约一米六五，笑起来有酒窝"
    fixed, notes = verify_basis(reply, _ctx(understandings, source))
    assert _card(fixed, "林晚").appearance_basis == Basis.INFERRED
    assert _card(fixed, "林晚").outfit_basis == Basis.FROM_TEXT  # 只改有问题的字段
    [note] = [n for n in notes if "林晚·外貌" in n]
    assert "身高约一米六五" in note and "笑起来有酒窝" in note and "鹅蛋脸" not in note
    assert "也可能是原文换了说法" in note  # 按字面比对会有误判，提示里说清楚


def test_clause_in_full_text_counts_even_if_not_excerpted(understandings, source, reply_data):
    # 章节理解摘录不全时，原文里原样出现（至少 3 个字）的句子也算有出处
    reply = _reply(reply_data)
    lin = _card(reply, "林晚")
    lin.appearance = lin.appearance + "，顾家老宅"
    fixed, _ = verify_basis(reply, _ctx(understandings, source))
    assert _card(fixed, "林晚").appearance_basis == Basis.FROM_TEXT


def test_short_clause_matching_somewhere_in_text_does_not_count(understandings, source, reply_data):
    # 两个字的句子在长篇里容易碰巧出现，只在全文里找到不算
    reply = _reply(reply_data)
    lin = _card(reply, "林晚")
    lin.appearance = lin.appearance + "，书房"
    fixed, _ = verify_basis(reply, _ctx(understandings, source))
    assert _card(fixed, "林晚").appearance_basis == Basis.INFERRED


def test_inferred_fields_are_left_alone(understandings, source, reply_data):
    reply = _reply(reply_data)
    before = _card(reply, "陈伯").model_copy()
    fixed, notes = verify_basis(reply, _ctx(understandings, source))
    assert _card(fixed, "陈伯") == before and not any("陈伯" in n for n in notes)


def test_bible_node_runs_the_basis_check():
    assert N2.autofix is verify_basis


def test_paraphrase_near_the_name_counts(understandings, source, reply_data):
    # 原文换了说法：提到林晚的段落里有“抖了抖肩上的水”，连续 3 个字以上能对上一半就算
    reply = _reply(reply_data)
    lin = _card(reply, "林晚")
    lin.appearance = lin.appearance + "，抖着肩上的水"
    fixed, _ = verify_basis(reply, _ctx(understandings, source))
    assert _card(fixed, "林晚").appearance_basis == Basis.FROM_TEXT
