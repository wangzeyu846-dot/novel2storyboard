import json

import pytest

from novel2storyboard.eval.budget import spent
from novel2storyboard.eval.report import build_report_data
from novel2storyboard.eval.results import ResultRow, append_row
from novel2storyboard.pipeline.cli import main


def _row(
    experiment="nodes_web",
    *,
    key="n3/plan",
    variant="frozen",
    judge_node="judge",
    status="ok",
    metrics=None,
    scores=None,
    prompt_version=3,
    novel="web",
    repeat=1,
):
    return ResultRow(
        experiment=experiment,
        novel=novel,
        key=key,
        variant=variant,
        repeat=repeat,
        judge_node=judge_node,
        status=status,
        reason=None,
        metrics=metrics or {},
        scores=scores or {},
        calls=None,
        prompt_version=prompt_version,
        judge_cost=0.0,
    )


def _call(evalruns, experiment, name, node, cost, kind="call"):
    calls = evalruns / experiment / "run" / "calls"
    calls.mkdir(parents=True, exist_ok=True)
    (calls / name).write_text(
        json.dumps({"kind": kind, "node": node, "cost": cost}), encoding="utf-8"
    )


def _fill(evalruns):
    out = evalruns / "nodes_web"
    for score in (2, 4, 5):
        append_row(out, _row(key=f"n3/p{score}", scores={"faithful": score}))
    append_row(out, _row(key="n3/bad", status="judge_failed"))
    append_row(out, _row(key="n3/x", variant="v4", scores={"faithful": 5}, prompt_version=4))
    append_row(out, _row(key="n3/y", metrics={"覆盖率": 0.5}, judge_node="judge_cross"))


def test_report_shows_mean_and_range_per_variant(tmp_path):
    _fill(tmp_path)
    text = build_report_data(tmp_path)
    assert "本文件由 n2s eval report 生成，不要手改" in text
    # frozen 组：2、4、5 → 平均 3.67，范围 2.00～5.00，3 条
    # 节点评测只有 1 次运行：各次运行的范围就是这个平均值本身，不伪造波动
    assert "| nodes_web | web | judge | frozen | n3/faithful | 1 | 3 | 3.67 | 3.67～3.67 |" in text
    assert "| nodes_web | web | judge | v4 | n3/faithful | 1 | 1 | 5.00 | 5.00～5.00 |" in text
    # 程序指标也有
    assert (
        "| nodes_web | web | judge_cross | frozen | n3/覆盖率 | 1 | 1 | 0.50 | 0.50～0.50 |" in text
    )
    versions = text.split("## Prompt 版本", 1)[1].split("##", 1)[0]
    assert "| nodes_web | web | judge | frozen | 3 |" in versions
    assert "| nodes_web | web | judge | v4 | 4 |" in versions


def test_report_excludes_judge_failures_from_means_but_counts_them(tmp_path):
    _fill(tmp_path)
    text = build_report_data(tmp_path)
    # 评委失败的行不计入平均（仍是 3 条），但状态统计里是 3 正常 + 1 评委失败
    assert "| nodes_web | web | judge | frozen | 3 | 0 | 0 | 1 | 0% |" in text
    assert "| nodes_web | web | judge | frozen | n3/faithful | 1 | 3 |" in text


def test_report_cost_equals_spent_without_double_counting(tmp_path):
    _fill(tmp_path)
    _call(tmp_path, "nodes_web", "a.1.json", "judge", 1.25)
    _call(tmp_path, "nodes_web", "b.1.json", "judge_cross", 0.5)
    _call(tmp_path, "nodes_web", "c.1.json", "n3", 0.25)
    _call(tmp_path, "nodes_web", "c.2.json", "n3", 99, kind="summary")  # 汇总记录不算
    _call(tmp_path, "compare_web", "d.1.json", "baseline_plan", 2.0)
    text = build_report_data(tmp_path)
    assert spent(tmp_path) == 4.0
    assert "| 总计 | 4.00 |" in text
    assert "| nodes_web | judge | 1.25 |" in text
    assert "| nodes_web | n3 | 0.25 |" in text
    assert "| compare_web | baseline_plan | 2.00 |" in text
    assert "预算 18.00 元" in text
    assert "评委合计 1.75" in text


def test_report_agreement_missing_and_present(tmp_path):
    _fill(tmp_path)
    assert "尚未做人工校准" in build_report_data(tmp_path)
    group = {"n": 10, "exact": 0.6, "within_one": 0.9, "by_metric": {"n3/faithful": [10, 0.6, 0.9]}}
    calibration = tmp_path / "calibration"
    calibration.mkdir()
    (calibration / "agreement.json").write_text(
        json.dumps({"judge_vs_human": group}), encoding="utf-8"
    )
    text = build_report_data(tmp_path)
    assert "尚未做人工校准" not in text
    # 旧的 agreement.json 不记 variant 和评分卡版本，照样能读
    assert "| 未知 | judge 与人工 | 未知 | 10 | 60% | 90% |" in text
    assert "| 未知 | judge 与人工 | n3/faithful | 10 | 60% | 90% |" in text


def test_report_command_writes_file_and_fails_without_results(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["eval", "report"]) == 1
    assert "没有" in capsys.readouterr().out
    _fill(tmp_path / "evalruns")
    assert main(["eval", "report"]) == 0
    assert (
        (tmp_path / "docs" / "eval" / "report-data.md")
        .read_text(encoding="utf-8")
        .startswith("<!--")
    )


def test_report_separates_same_named_metric_by_node(tmp_path):
    out = tmp_path / "nodes_web"
    append_row(out, _row(key="n4/E01", scores={"faithful": 2}))
    append_row(out, _row(key="n4/E02", scores={"faithful": 4}))
    append_row(out, _row(key="n5/E01", scores={"faithful": 5}))
    text = build_report_data(tmp_path)
    assert "| nodes_web | web | judge | frozen | n4/faithful | 1 | 2 | 3.00 | 3.00～3.00 |" in text
    assert "| nodes_web | web | judge | frozen | n5/faithful | 1 | 1 | 5.00 | 5.00～5.00 |" in text


def test_report_treats_empty_agreement_file_as_not_calibrated(tmp_path):
    _fill(tmp_path)
    (tmp_path / "calibration").mkdir()
    (tmp_path / "calibration" / "agreement.json").write_text("{}", encoding="utf-8")
    text = build_report_data(tmp_path)
    assert "尚未做人工校准" in text and "| 比较 |" not in text


def test_report_refuses_metric_and_score_with_same_name(tmp_path):
    append_row(tmp_path / "nodes_web", _row(metrics={"faithful": 0.5}, scores={"faithful": 4}))
    with pytest.raises(ValueError, match="重名"):
        build_report_data(tmp_path)


def test_report_command_fails_on_existing_dir_without_rows_and_honors_paths(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "runs_x" / "nodes_web").mkdir(parents=True)
    assert main(["eval", "report", "--evalruns", "runs_x"]) == 1
    assert "没有" in capsys.readouterr().out
    _fill(tmp_path / "runs_x")
    assert main(["eval", "report", "--evalruns", "runs_x", "--out", "out/data.md"]) == 0
    assert (tmp_path / "out" / "data.md").is_file()
    assert main(["eval", "report", "--evalruns", "runs_x", "--out", "out/data.md/x.md"]) == 1
    assert "写不了" in capsys.readouterr().out
