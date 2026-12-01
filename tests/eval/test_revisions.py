"""“每集平均要改几处”（用户决定，2026-11-18）：以最终分镜 n5 为准，同一集多行取最大值。"""

import json

from novel2storyboard.eval.calibration import HumanLabel
from novel2storyboard.eval.report import build_report_data
from novel2storyboard.eval.results import ResultRow, append_row
from novel2storyboard.eval.revisions import Revisions, revision_summary


def _label(key, metric, *, revise=None, count=None, novel="web"):
    return HumanLabel(
        row_no=2,
        novel=novel,
        key=key,
        metric=metric,
        agree=True,
        my_score=4,
        revise=revise,
        revise_count=count,
    )


def _rows(*keys):
    return [
        ResultRow(
            experiment="nodes_web",
            novel="web",
            key=key,
            variant="frozen",
            repeat=1,
            judge_node="judge",
            status="ok",
            reason=None,
            metrics={},
            scores={"faithful": 4},
            calls=None,
            prompt_version=1,
            judge_cost=0.0,
        )
        for key in keys
    ]


def test_counts_only_storyboards_and_takes_max_per_episode():
    labels = [
        _label("n5/E01", "faithful", revise=True, count=3),
        _label("n5/E01", "drawable", revise=True, count=3),  # 同一集各行填同一个总数，不重复计
        _label("n5/E02", "faithful", revise=True, count=1),
        _label("n5/E02", "one_beat", revise=True),  # 只在一行填了数，也不出错
        _label("n5/E03", "faithful", revise=False),  # 不用改 = 0 处
        _label("n5/E04", "faithful"),  # 什么都没填，不计入
        _label("n4/E01", "faithful", revise=True, count=9),  # 剧本不计
    ]
    rows = _rows("n5/E01", "n5/E02", "n5/E03", "n5/E04", "n4/E01")
    summary, problems = revision_summary(labels, rows)
    assert summary == [Revisions(novel="web", episodes=3, total=4, mean=4 / 3)]
    assert problems == []


def test_empty_without_any_storyboard_answer():
    labels = [_label("n4/E01", "faithful", revise=True, count=2)]
    assert revision_summary(labels, _rows("n4/E01")) == ([], [])


def test_report_shows_revisions_from_agreement_file(tmp_path):
    append_row(
        tmp_path / "nodes_web",
        ResultRow(
            experiment="nodes_web",
            novel="web",
            key="n5/E01",
            variant="frozen",
            repeat=1,
            judge_node="judge",
            status="ok",
            reason=None,
            metrics={},
            scores={"faithful": 4},
            calls=None,
            prompt_version=1,
            judge_cost=0.0,
        ),
    )
    (tmp_path / "calibration").mkdir()
    payload = {"revisions": {"episodes": 3, "total": 4, "mean": 4 / 3}}
    (tmp_path / "calibration" / "agreement.json").write_text(json.dumps(payload), encoding="utf-8")
    text = build_report_data(tmp_path)
    assert "| 未知 | （未分作品） | 3 | 4 | 1.33 |" in text
