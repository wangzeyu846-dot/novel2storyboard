"""固定审核写入口：无密钥保存与确认，响应和文件都来自真实隔离作品。"""

import pytest

from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n2_bible import BibleDraft
from novel2storyboard.pipeline.store import BIBLE, BIBLE_DRAFT, PLAN, POINTS
from novel2storyboard.schema import StoryBible


def test_edit_character_then_approve_without_model_calls(
    review1_http, review1_changes, storage_bytes
):
    app, client, pid, store = review1_http
    before = storage_bytes(store.root)
    change = review1_changes[2]
    change["values"]["appearance"] = "作者确认的银色短发"
    response = client.post(f"/projects/{pid}/review1/edit", json=change)
    assert response.status_code == 200
    data = response.json()
    assert data["readOnly"] is False
    assert data["characters"][0]["card"]["appearance"] == "作者确认的银色短发"
    assert client.get(f"/projects/{pid}/review1").json() == data
    assert store.read(BIBLE_DRAFT, BibleDraft).characters[0].appearance == "作者确认的银色短发"
    assert not review1_is_current(store)
    approved = client.post(f"/projects/{pid}/review1/approve")
    assert approved.status_code == 200
    assert next(s for s in approved.json()["steps"] if s["id"] == "review1")["status"] == "approved"
    assert all(store.exists(key) for key in (BIBLE, PLAN, POINTS))
    assert store.read(BIBLE, StoryBible).characters[0].appearance == "作者确认的银色短发"
    assert review1_is_current(store)
    assert (
        app.state.projects.index.record(pid).updated_at == approved.json()["project"]["updatedAt"]
    )
    after = storage_bytes(store.root)
    for path, body in before.items():
        if path.parts[0] in {"calls", "n4", "n5"} or path.name == "source.json":
            assert after[path] == body


def test_placeholder_save_succeeds_but_approval_is_located_and_rejected(
    review1_http,
    review1_changes,
    storage_bytes,
    assert_failed_author_operation,
):
    app, client, pid, store = review1_http
    change = review1_changes[2]
    change["values"]["appearance"] = "【待人工补充】"
    saved = client.post(f"/projects/{pid}/review1/edit", json=change)
    assert saved.status_code == 200
    expected = {"section": "characters", "characterId": "C01", "field": "appearance"}
    assert any(
        i["code"] == "placeholder" and i["target"] == expected for i in saved.json()["issues"]
    )
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/review1/approve")
    assert response.status_code == 422
    assert any(
        i["code"] == "placeholder" and i["target"] == expected for i in response.json()["issues"]
    )
    assert_failed_author_operation(app.state.projects.root, pid, before)
    assert not review1_is_current(store)


@pytest.mark.parametrize("operation", range(6))
def test_each_edit_returns_recomputed_snapshot(review1_http, review1_changes, operation):
    _, client, pid, _ = review1_http
    response = client.post(f"/projects/{pid}/review1/edit", json=review1_changes[operation])
    assert response.status_code == 200
    data = response.json()
    assert data == client.get(f"/projects/{pid}/review1").json()
    assert data["readOnly"] is False
    points = data["chapters"][0]["points"]
    if operation == 0:
        point = next(p for p in points if p["summary"] == "作者补充的情节点")
        assert point["decisionStatus"] == "missing" and point["paragraphText"]
    elif operation == 1:
        assert not any(p["plotPointId"] == "P01-02" for p in points)
        assert not any(d["plotPointId"] == "P01-02" for d in data["dropped"])
    elif operation == 3:
        assert data["locations"][0]["card"]["description"] == "亮着一盏台灯"
    elif operation == 4:
        assert data["episodes"][0]["title"] == "雨夜"
        assert any(i["code"] == "unassigned_plot_point" for i in data["issues"])
    elif operation == 5:
        assert next(p for p in points if p["plotPointId"] == "P01-02")["decisionStatus"] == "keep"
        assert any(i["code"] == "unassigned_plot_point" for i in data["issues"])


def test_author_save_keeps_degraded_history(review1_http, review1_changes):
    _, client, pid, store = review1_http
    store.write(
        BIBLE_DRAFT,
        store.read(BIBLE_DRAFT, BibleDraft),
        input_fingerprint="原指纹",
        degraded=True,
        warnings=["历史降级提示"],
    )
    before = store.state(BIBLE_DRAFT)
    assert client.post(f"/projects/{pid}/review1/edit", json=review1_changes[2]).status_code == 200
    assert store.state(BIBLE_DRAFT) == before
    assert client.post(f"/projects/{pid}/review1/approve").status_code == 200
    assert store.state(BIBLE_DRAFT).degraded
    assert store.state(BIBLE_DRAFT).warnings == ["历史降级提示"]
