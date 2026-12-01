"""设定库页：程序改标（ADR-027）之后，被点名的句子仍要能看到。"""

from novel2storyboard.pipeline.nodes.n2_bible import Basis
from novel2storyboard.server.views.review1 import review1_view

FABRICATED = "笑起来有酒窝"


def test_view_lists_clauses_of_relabelled_inferred_field(
    staged_store, understandings, source, config, relabelled_draft
):
    fixed = relabelled_draft(staged_store, understandings, source, FABRICATED)
    assert next(c for c in fixed.characters if c.name == "林晚").appearance_basis == Basis.INFERRED
    card = next(
        c for c in review1_view(staged_store, source, config).characters if c.card.name == "林晚"
    )
    assert card.card.appearance_basis == Basis.INFERRED
    assert FABRICATED in card.unsupported["appearance"]


def test_clean_inferred_field_has_no_highlight(staged_store, source, config):
    view = review1_view(staged_store, source, config)
    for c in view.characters + view.locations:
        for clauses in c.unsupported.values():
            assert clauses  # 只列出真有句子找不到出处的字段
