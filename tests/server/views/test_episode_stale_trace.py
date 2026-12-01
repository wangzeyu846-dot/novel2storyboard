"""剧本重新生成后，分镜里的 line_ids 对不上新剧本：保存要给出明确指引，追溯链不能显示成空的“精确”。"""

from novel2storyboard.pipeline.edits import save_board
from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import board_key
from novel2storyboard.server.views.episode import episode_view


def test_save_board_rejection_points_to_regenerating_board(finished, source, config):
    store, _ = finished
    doc = load_episode(store, board_key("E01"))
    doc.episode.scenes[0].shots[0].line_ids = ["E01-L99-OLD"]
    issues = save_board(store, "E01", doc, source, config)
    assert issues and issues[0].code == "unknown_line_id"
    assert "剧本已重新生成，请重新生成本集分镜" in issues[0].message


def test_trace_falls_back_to_approximate_when_no_line_id_matches(
    finished, source, config, edit_json, stale_line_ids
):
    store, _ = finished
    stale_line_ids(store, edit_json)
    view = episode_view(store, "E01", source, config)
    first = view.shots[0].trace
    assert first.approximate and not first.lines
    assert first.plot_points  # 退回按段落重叠找情节点，不是空的“精确”


def test_trace_stays_exact_when_line_ids_match(finished, source, config):
    store, _ = finished
    trace = episode_view(store, "E01", source, config).shots[0].trace
    assert not trace.approximate and trace.lines
