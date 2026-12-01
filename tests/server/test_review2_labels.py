"""覆盖清单只转换展示，不改变核心差异数量与顺序。"""

import pytest

from novel2storyboard.pipeline.episode_io import load_episode


def test_human_changes_use_current_and_pristine_shot_labels(board_edit, edit_json):
    from novel2storyboard.server.labels import human_change_labels

    store, doc, _, _ = board_edit
    old_first = doc.episode.scenes[0].shots[0].shot_id
    last = doc.episode.scenes[-1].shots[0].shot_id

    def remove_scene(d):
        d["episode"]["scenes"].pop(0)
        d["episode"]["scenes"][-1]["shots"][0]["order"] = 123

    edit_json(store, "n5/E01", remove_scene)
    current = load_episode(store, "n5/E01")
    scene_no = len(current.episode.scenes)
    changes = [last, f"{old_first}（已删除）"]
    assert human_change_labels(store, "n5/E01", changes) == [
        f"第 {scene_no} 场 · 镜 123",
        "第 1 场 · 镜 01（已删除）",
    ]
    assert human_change_labels(store, "n5/E01", changes, include_episode=True) == [
        f"第 1 集 · 第 {scene_no} 场 · 镜 123",
        "第 1 集 · 第 1 场 · 镜 01（已删除）",
    ]


@pytest.mark.parametrize("broken", ["missing", "duplicate", "invalid"])
def test_unknown_labels_keep_each_change_safely(board_edit, edit_json, broken):
    from novel2storyboard.server.labels import human_change_labels

    store, _, shot, _ = board_edit
    if broken == "missing":
        store.path("n5/E01").unlink()
    elif broken == "invalid":
        store.path("n5/E01").write_text("{损坏")
    else:
        edit_json(
            store,
            "n5/E01",
            lambda d: d["episode"]["scenes"][0]["shots"].append(
                next(
                    s
                    for sc in d["episode"]["scenes"]
                    for s in sc["shots"]
                    if s["shot_id"] == shot.shot_id
                )
            ),
        )
    labels = human_change_labels(store, "n5/E01", [shot.shot_id, "E01-S99-K99（已删除）"])
    assert len(labels) == 2
    assert all("第 1 集" in label and "E01" not in label for label in labels)
    assert "已删除" in labels[1]


def test_malformed_shot_identifier_uses_safe_episode_label(board_edit, edit_json):
    from novel2storyboard.server.labels import human_change_labels

    store, _, shot, _ = board_edit

    def change(d):
        next(
            s for sc in d["episode"]["scenes"] for s in sc["shots"] if s["shot_id"] == shot.shot_id
        )["shot_id"] = "旧的不规范镜头编号"

    edit_json(store, "n5/E01", change)
    labels = human_change_labels(
        store, "n5/E01", ["旧的不规范镜头编号", "n5/E01（文件被改动过，且已无法读取）"]
    )
    assert labels == [
        "第 1 集分镜（镜头位置无法确定）",
        "第 1 集分镜（文件被改动过，且已无法读取）",
    ]


@pytest.mark.parametrize("source_key,deleted", [("n5/E01", False), ("n5/E01.pristine", True)])
def test_ambiguous_display_numbers_fall_back_to_episode(board_edit, edit_json, source_key, deleted):
    from novel2storyboard.server.labels import human_change_labels

    store, doc, _, _ = board_edit
    shots = doc.episode.scenes[0].shots

    def change(d):
        d["episode"]["scenes"][0]["shots"][1]["order"] = d["episode"]["scenes"][0]["shots"][0][
            "order"
        ]

    edit_json(store, source_key, change)
    suffix = "（已删除）" if deleted else ""
    assert (
        human_change_labels(store, "n5/E01", [shots[0].shot_id + suffix, shots[1].shot_id + suffix])
        == ["第 1 集分镜（镜头位置无法确定）" + suffix] * 2
    )
