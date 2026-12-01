"""人工校准的记录：按 variant 分文件保存、样本身份校验、写失败的中文提示（I7、I10、M1）。"""

import csv
import json
import os
from pathlib import Path

import pytest

from novel2storyboard.eval.calibration import HumanLabel, import_sheet
from novel2storyboard.eval.report import build_report_data
from novel2storyboard.eval.results import ResultRow, append_row
from novel2storyboard.eval.revisions import Revisions, revision_summary
from novel2storyboard.pipeline.cli import main

HEADER = ["编号", "作品", "产物", "指标", "评委分数", "评委理由"]
HEADER += ["同意吗(是/否)", "我的分数", "要改吗(是/否)", "改几处"]


def _row(key, scores, *, variant="frozen", judge_node="judge", rubric_version=None):
    return ResultRow(
        experiment="nodes_web",
        novel="web",
        key=key,
        variant=variant,
        repeat=1,
        judge_node=judge_node,
        status="ok",
        reason=None,
        metrics={},
        scores=scores,
        calls=None,
        prompt_version=1,
        judge_cost=0.0,
        rubric_version=rubric_version,
    )


def _sheet(path: Path, lines: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        writer.writerows(lines)
    return path


def _label(key, *, novel="web", revise=None, count=None, count_invalid=False):
    return HumanLabel(
        row_no=2,
        novel=novel,
        key=key,
        metric="faithful",
        agree=True,
        my_score=4,
        revise=revise,
        revise_count=count,
        count_invalid=count_invalid,
    )


# ---- I10：样本身份、写坏的“改几处” ----


def test_revisions_only_count_labels_matching_real_storyboard_rows():
    rows = [_row("n5/E01", {"faithful": 4})]
    labels = [
        _label("n5/E01", revise=True, count=2),
        _label("n5/E99", novel="不存在的作品", revise=True, count=100),
    ]
    found, problems = revision_summary(labels, rows)
    assert found == [Revisions(novel="web", episodes=1, total=2, mean=2.0)]
    assert len(problems) == 1 and "不存在的作品" in problems[0] and "n5/E99" in problems[0]
    # 结果行为空（比如 variant 写错）时一条也不统计
    assert revision_summary(labels, [])[0] == []


def test_broken_count_drops_the_episode_instead_of_counting_zero(tmp_path):
    path = _sheet(
        tmp_path / "s.csv",
        [
            ["1", "web", "n5/E01", "faithful", "4", "", "是", "", "否", "2处"],
            ["2", "web", "n5/E02", "faithful", "4", "", "是", "", "否", ""],
        ],
    )
    labels, problems = import_sheet(path)
    assert [label.key for label in labels] == ["n5/E01", "n5/E02"]  # 评分部分照常保留
    assert len(problems) == 1 and "改几处" in problems[0]
    assert labels[0].count_invalid and not labels[1].count_invalid
    rows = [_row("n5/E01", {"faithful": 4}), _row("n5/E02", {"faithful": 4})]
    found, notes = revision_summary(labels, rows)
    # E01 写坏：不当 0，也不进分母；E02 明确“否”记 0
    assert found == [Revisions(novel="web", episodes=1, total=0, mean=0.0)]
    assert any("n5/E01" in note for note in notes)


def test_revisions_are_reported_per_novel():
    rows = [_row("n5/E01", {"faithful": 4})]
    rows.append(_row("n5/E01", {"faithful": 4}).model_copy(update={"novel": "aq"}))
    labels = [_label("n5/E01", revise=True, count=2), _label("n5/E01", novel="aq", count=6)]
    found, _ = revision_summary(labels, rows)
    assert [(r.novel, r.total) for r in found] == [("aq", 6), ("web", 2)]


# ---- I7 + I10：agree → 一致程度文件 → report ----


def _agree(tmp_path, sheet, variant):
    lines: list[str] = []
    argv = ["eval", "agree", "--sheet", str(sheet), "--from", "evalruns/nodes_web"]
    assert main([*argv, "--variant", variant], out=lines.append) == 0
    return lines


def test_agree_keeps_each_variant_and_report_lists_them_side_by_side(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "evalruns" / "nodes_web"
    append_row(out, _row("n5/E01", {"faithful": 2}, rubric_version=2))
    append_row(out, _row("n5/E01", {"faithful": 4}, variant="v2", rubric_version=3))
    sheet = _sheet(
        tmp_path / "s.csv",
        [
            ["1", "web", "n5/E01", "faithful", "2", "", "否", "4", "是", "3"],
            ["2", "不存在的作品", "n5/E99", "faithful", "5", "", "是", "", "是", "100"],
        ],
    )
    _agree(tmp_path, sheet, "frozen")
    lines = _agree(tmp_path, sheet, "v2")
    assert any("n5/E99" in line for line in lines)
    calibration = tmp_path / "evalruns" / "calibration"
    before = json.loads((calibration / "agreement-frozen.json").read_text(encoding="utf-8"))
    after = json.loads((calibration / "agreement-v2.json").read_text(encoding="utf-8"))
    assert before["variant"] == "frozen" and after["variant"] == "v2"
    assert before["sheet"] == "s.csv" and before["imported_at"]
    assert before["judge_vs_human"]["exact"] == 0.0 and after["judge_vs_human"]["exact"] == 1.0
    assert before["rubric_versions"] == {"n5": [2]} and after["rubric_versions"] == {"n5": [3]}
    text = build_report_data(tmp_path / "evalruns")
    assert "| frozen | judge 与人工 | n5 第 2 版 | 1 | 0% | 0% |" in text
    assert "| v2 | judge 与人工 | n5 第 3 版 | 1 | 100% | 100% |" in text
    # 不存在的样本填的 100 处不进统计：每个 variant 都只有 web 的 E01，3 处
    assert "| frozen | web | 1 | 3 | 3.00 |" in text
    assert "| v2 | web | 1 | 3 | 3.00 |" in text
    assert "102" not in text


def test_report_still_reads_legacy_agreement_file(tmp_path):
    append_row(tmp_path / "nodes_web", _row("n5/E01", {"faithful": 4}))
    group = {"n": 10, "exact": 0.6, "within_one": 0.9, "by_metric": {"n3/faithful": [10, 0.6, 0.9]}}
    payload = {"judge_vs_human": group, "revisions": {"episodes": 3, "total": 4, "mean": 4 / 3}}
    (tmp_path / "calibration").mkdir()
    (tmp_path / "calibration" / "agreement.json").write_text(json.dumps(payload), encoding="utf-8")
    text = build_report_data(tmp_path)
    assert "| 未知 | judge 与人工 | 未知 | 10 | 60% | 90% |" in text
    assert "| 未知 | （未分作品） | 3 | 4 | 1.33 |" in text


# ---- M1：写不出来时给中文提示，不破坏原有文件 ----


@pytest.mark.skipif(os.geteuid() == 0, reason="root 不受目录权限限制，造不出写失败")
def test_write_failures_are_reported_in_chinese(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "evalruns" / "nodes_web"
    append_row(out, _row("n5/E01", {"faithful": 2}))
    (tmp_path / "taken").mkdir()
    lines: list[str] = []
    argv = ["eval", "sheet", "--from", str(out), "--out", "taken"]
    assert main(argv, out=lines.append) == 1
    assert any("写不了" in line and "taken" in line for line in lines)

    sheet = _sheet(
        tmp_path / "s.csv", [["1", "web", "n5/E01", "faithful", "2", "", "是", "", "", ""]]
    )
    _agree(tmp_path, sheet, "frozen")
    target = tmp_path / "evalruns" / "calibration" / "agreement-frozen.json"
    kept = target.read_bytes()
    target.parent.chmod(0o500)  # 目录只读：新文件写不进去
    try:
        lines = []
        argv = ["eval", "agree", "--sheet", str(sheet), "--from", str(out)]
        assert main(argv, out=lines.append) == 1
    finally:
        target.parent.chmod(0o700)
    assert any("写不了" in line and "agreement-frozen.json" in line for line in lines)
    assert target.read_bytes() == kept
