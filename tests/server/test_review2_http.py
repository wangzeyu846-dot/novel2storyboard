"""四个写入口经真实隔离作品验证；所有操作均禁止创建模型。"""

import pytest

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import RunStore


def test_edit_reads_latest_then_approve_and_reopen(review2_http, storage_bytes):
    app, client, pid, store, shot, values = review2_http
    base = f"/projects/{pid}/episodes/E01"
    before = storage_bytes(store.root)
    values["summary"] = "作者修改的镜头"
    saved = client.post(f"{base}/shots/{shot.shot_id}/edit", json=values)
    assert saved.status_code == 200
    assert saved.json()["readOnly"] is False
    assert saved.json() == client.get(base).json()
    assert next(c for c in saved.json()["shots"] if c["shot"]["shotId"] == shot.shot_id)["edited"]
    approved = client.post(f"{base}/approve")
    assert approved.status_code == 200
    assert all(c["shot"]["status"] == "approved" for c in approved.json()["shots"])
    units = {u["key"]: u for u in client.get(f"/projects/{pid}/overview").json()["units"]}
    assert units["review2/E01"]["status"] == "approved"
    assert units["review2/E02"]["status"] == "awaiting_review"
    values["summary"] = "作者再次修改"
    assert client.post(f"{base}/shots/{shot.shot_id}/edit", json=values).status_code == 200
    assert RunStore(store.root).state("n5/E01").status.value == "awaiting_review"
    after = storage_bytes(store.root)
    for path, body in before.items():
        if str(path) not in {"n5/E01.json", "state.json"}:
            assert after[path] == body
    assert app.state.jobs.current(pid) is None


def test_dialogue_warnings_survive_snapshot_refresh_without_writes(review2_http, storage_bytes):
    _, client, pid, store, shot, values = review2_http
    base = f"/projects/{pid}/episodes/E01"
    original = values["dialogues"].copy()
    values["dialogues"][0] = "作者台词"
    saved = client.post(f"{base}/shots/{shot.shot_id}/edit", json=values)
    assert saved.status_code == 200
    for response in (saved, client.get(base), client.post(f"{base}/approve"), client.get(base)):
        assert response.status_code == 200
        warnings = [w for w in response.json()["warnings"] if "分镜里的台词和剧本不一致" in w]
        assert len(warnings) == 1 and "作者台词" in warnings[0]
    before = storage_bytes(store.root)
    assert client.get(base).status_code == 200
    assert storage_bytes(store.root) == before
    assert "作者台词" not in str(RunStore(store.root).state("n5/E01").warnings)
    values["dialogues"] = original
    restored = client.post(f"{base}/shots/{shot.shot_id}/edit", json=values)
    assert restored.status_code == 200
    assert not any("作者台词" in w for w in restored.json()["warnings"])


@pytest.mark.parametrize("operation", ["handled", "delete"])
def test_handle_delete_return_current_snapshot(review2_http, operation):
    _, client, pid, store, shot, _ = review2_http
    base = f"/projects/{pid}/episodes/E01"
    response = client.post(f"{base}/shots/{shot.shot_id}/{operation}")
    assert response.status_code == 200
    assert client.get(base).json() == response.json()
    if operation == "delete":
        assert shot.shot_id in response.json()["deleted"]
        assert not any(c["shot"]["shotId"] == shot.shot_id for c in response.json()["shots"])
    assert load_episode(store, "n5/E01.pristine")


def test_delete_failure_locates_remaining_candidate_shot(
    review2_http, storage_bytes, assert_failed_author_operation, monkeypatch
):
    from novel2storyboard.schema.common import ValidationIssue
    from novel2storyboard.server import review2_changes

    app, client, pid, store, _, _ = review2_http
    first, remaining = load_episode(store, "n5/E01").episode.scenes[0].shots[:2]
    # 模拟核心返回标准位置诊断，删除后第一个数组位置应指向原第二镜。
    monkeypatch.setattr(
        review2_changes,
        "save_board",
        lambda *args: [
            ValidationIssue(
                "invalid_value", "episode.scenes[0].shots[0].summary", "请修改镜头内容。"
            )
        ],
    )
    before = storage_bytes(app.state.projects.root)
    response = client.post(f"/projects/{pid}/episodes/E01/shots/{first.shot_id}/delete")
    assert response.status_code == 422
    assert response.json()["issues"][0]["target"] == {
        "section": "shot",
        "episodeId": "E01",
        "shotId": remaining.shot_id,
        "field": "summary",
    }
    assert_failed_author_operation(app.state.projects.root, pid, before)
