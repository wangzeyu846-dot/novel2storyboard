"""含“【待人工补充】”的镜头卡：醒目显示、计入“有提示”，标记为已处理要被拒绝。"""

from novel2storyboard.server.views.episode import episode_view


def test_card_data_lists_placeholder_fields(finished, source, config, edit_json, make_fallback):
    store, _ = finished
    make_fallback(store, edit_json, needs_human=False)  # 命令行手改出来的：没有保底状态
    view = episode_view(store, "E01", source, config)
    first, rest = view.shots[0], view.shots[1:]
    assert set(first.placeholders) == {"summary", "keyframe"}
    assert all(not c.placeholders for c in rest)
