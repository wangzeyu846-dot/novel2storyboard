"""N1 的“原文摘录”是否真在原文里：程序核对，N2 评委材料里标出找不到的（I9）。"""

import pytest

from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.eval.materials import judge_materials
from novel2storyboard.eval.metrics import node_metrics

FAKE = "紫色头发，脸上有星形胎记"
MARK = "⚠ 原文中找不到这句"


def _inject(edit_json, store) -> None:
    edit_json(
        store,
        "n1/ch01",
        lambda data: data["character_mentions"][0]["appearance_quotes"].append(FAKE),
    )


def test_quote_ratio_is_one_for_verbatim_quotes(finished, source, config):
    store, _ = finished
    # 第 1 章示例有 4 条摘录（外貌 2 条、地点 2 条），都是原文照抄
    assert node_metrics(store, "n1/ch01", source, config) == {
        "paragraph_coverage": 1.0,
        "quote_found_ratio": 1.0,
    }


def test_quote_ratio_drops_when_a_quote_is_made_up(finished, source, config, edit_json):
    store, _ = finished
    _inject(edit_json, store)
    assert node_metrics(store, "n1/ch01", source, config)["quote_found_ratio"] == pytest.approx(
        4 / 5
    )


def test_quote_ratio_is_omitted_without_quotes(finished, source, config, edit_json):
    store, _ = finished

    def clear(data):
        for mention in data["character_mentions"]:
            mention["appearance_quotes"] = []
        for mention in data["location_mentions"]:
            mention["description_quotes"] = []

    edit_json(store, "n1/ch01", clear)
    assert "quote_found_ratio" not in node_metrics(store, "n1/ch01", source, config)


def test_n2_materials_mark_quotes_missing_from_source(finished, source, edit_json):
    store, _ = finished
    _inject(edit_json, store)
    mentions = judge_materials(store, source, "n2/bible_draft")["mentions"]
    quotes = [q for m in mentions["character_mentions"] for q in m["appearance_quotes"]]
    assert f"{FAKE} {MARK}" in quotes
    # 原文里真有的摘录不加标记
    assert all(MARK not in q for q in quotes if not q.startswith(FAKE))
    places = [q for m in mentions["location_mentions"] for q in m["description_quotes"]]
    assert places and all(MARK not in q for q in places)


def test_n2_rubric_says_marked_quotes_are_not_evidence():
    rubric = load_rubric("n2")
    assert rubric.version == 2
    assert "⚠" in rubric.text and "from_text" in rubric.text
