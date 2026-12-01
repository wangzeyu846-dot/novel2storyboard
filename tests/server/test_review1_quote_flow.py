"""HTTP 审核仍由原关口和依赖指纹决定报价、重新审核和下游过期。"""

import pytest

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.nodes.n3_plan import EpisodePlan
from novel2storyboard.pipeline.store import PLAN_DRAFT, RunStore
from novel2storyboard.server.review1_models import CharacterValues, EpisodeValues


def test_approved_review1_changes_next_quote_and_invalidates_old_quote(
    review1_http, review1_changes, storage_bytes
):
    app, client, pid, store = review1_http
    app.state.quotes.available_keys = frozenset({"DEEPSEEK_API_KEY"})
    old = client.post(
        f"/projects/{pid}/estimate", json={"action": "rerun", "key": "n1/ch01"}
    ).json()
    assert client.post(f"/projects/{pid}/review1/edit", json=review1_changes[2]).status_code == 200
    assert client.post(f"/projects/{pid}/review1/approve").status_code == 200
    before = storage_bytes(store.root / "calls")
    refused = client.post(
        f"/projects/{pid}/jobs",
        json={"quoteId": old["quoteId"], "requestId": "旧报价", "force": True},
    )
    assert refused.status_code == 409 and refused.json()["issues"][0]["code"] == "quote_changed"
    assert storage_bytes(store.root / "calls") == before
    quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
    if not store.exists("n4/E01"):
        assert quote["scope"] == "review2" and quote["calls"] == 4
        assert {line["node"] for line in quote["lines"]} == {"n4", "n5"}
    else:
        assert quote["scope"] == "none"
        assert any(i["code"] == "nothing_to_run" for i in quote["blockedIssues"])
    review1_changes[2]["values"]["appearance"] = "再次修改的外貌"
    assert client.post(f"/projects/{pid}/review1/edit", json=review1_changes[2]).status_code == 200
    response = client.post(
        f"/projects/{pid}/jobs",
        json={"quoteId": quote["quoteId"], "requestId": "保存前报价", "force": False},
    )
    assert response.status_code == 409 and response.json()["issues"][0]["code"] == "quote_changed"
    assert storage_bytes(store.root / "calls") == before


@pytest.mark.parametrize("change_kind", ["appearance", "last_title"])
def test_edit_after_approval_reopens_gate_before_staleness(
    review1_http, review1_changes, change_kind, storage_bytes
):
    _, client, pid, store = review1_http
    assert client.post(f"/projects/{pid}/review1/approve").status_code == 200
    change = review1_changes[2]
    card = store.read("n2/bible_draft", BibleDraft).characters[0]
    change["values"] = CharacterValues.model_validate(
        card.model_dump(exclude={"character_id"})
    ).model_dump()
    change["values"]["appearance"] = "只改外貌的银色短发"
    if change_kind == "last_title":
        episode = store.read(PLAN_DRAFT, EpisodePlan).episodes[-1]
        values = EpisodeValues.model_validate(
            episode.model_dump(exclude={"episode_id"})
        ).model_dump()
        values["title"] = "作者修改末集标题"
        change = {"kind": "updateEpisode", "episodeId": episode.episode_id, "values": values}
    before = storage_bytes(store.root)
    assert client.post(f"/projects/{pid}/review1/edit", json=change).status_code == 200
    assert not review1_is_current(store)
    overview = client.get(f"/projects/{pid}/overview").json()
    unit = next(u for u in overview["units"] if u["key"] == "review1")
    assert unit["status"] == "awaiting_review" and "重新审核" in unit["staleReason"]
    assert not any(
        u["staleReason"] for u in overview["units"] if u["key"].startswith(("n4/", "n5/"))
    )
    quote = client.post(f"/projects/{pid}/estimate", json={"action": "run"}).json()
    assert quote["scope"] == "none" and quote["calls"] == 0
    assert client.post(f"/projects/{pid}/review1/approve").status_code == 200
    assert review1_is_current(store)
    new_store = RunStore(store.root)
    if store.exists("n4/E01"):
        assert not new_store.state("n4/E01").stale_reason
        assert not new_store.state("n5/E01").stale_reason
        assert bool(new_store.state("n4/E02").stale_reason) == (change_kind == "last_title")
        assert bool(new_store.state("n5/E02").stale_reason) == (change_kind == "last_title")
    after = storage_bytes(store.root)
    for path, body in before.items():
        if path.parts[0] in {"calls", "n4", "n5"}:
            assert after[path] == body


@pytest.mark.parametrize("review1_storage_case", ["finished"], indirect=True)
def test_approve_overview_reopens_author_edited_approved_board(
    review1_http, source, config, edit_json, storage_bytes
):
    from novel2storyboard.pipeline.review import confirm_review2

    _, client, pid, store = review1_http
    assert confirm_review2(store, "E01", source, config).ok
    edit_json(
        store,
        "n5/E01",
        lambda d: d["episode"]["scenes"][0]["shots"][0].update(action="作者修改后的动作"),
    )
    before = storage_bytes(store.root)
    response = client.post(f"/projects/{pid}/review1/approve")
    assert response.status_code == 200
    units = {u["key"]: u for u in response.json()["units"]}
    assert units["n5/E01"]["status"] == "awaiting_review"
    assert units["review2/E01"]["status"] == "awaiting_review"
    assert client.get(f"/projects/{pid}/overview").json() == response.json()
    assert store.state("n5/E01").status.value == "awaiting_review"
    after = storage_bytes(store.root)
    for path, body in before.items():
        if path.parts[0] in {"calls", "n4", "n5"}:
            assert after[path] == body
