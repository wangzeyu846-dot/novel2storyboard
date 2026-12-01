import csv
import json

import pytest

from novel2storyboard.eval.agreement import compare_runs
from novel2storyboard.eval.calibration import HumanLabel, agreement, export_sheet, import_sheet
from novel2storyboard.eval.results import ResultRow, append_row
from novel2storyboard.pipeline.cli import main

HEADER = [
    "编号",
    "作品",
    "产物",
    "指标",
    "评委分数",
    "评委理由",
    "同意吗(是/否)",
    "我的分数",
    "要改吗(是/否)",
    "改几处",
]


def _row(
    key, scores, *, novel="web", judge_node="judge", status="ok", variant="frozen", notes=None
):
    return ResultRow(
        experiment="nodes_web",
        novel=novel,
        key=key,
        variant=variant,
        repeat=1,
        judge_node=judge_node,
        status=status,
        reason=None,
        metrics={},
        scores=scores,
        judge_notes=notes or {m: f"{key}的{m}理由；证据：「原文」" for m in scores},
        calls=None,
        prompt_version=1,
        judge_cost=0.0,
    )


def _write_sheet(path, lines, *, encoding="utf-8-sig"):
    with path.open("w", encoding=encoding, newline="") as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        writer.writerows(lines)


def _label(key, metric, my_score, *, agree=True):
    return HumanLabel(
        row_no=2,
        novel="web",
        key=key,
        metric=metric,
        agree=agree,
        my_score=my_score,
        revise=None,
        revise_count=None,
    )


def test_export_sheet_samples_each_node(tmp_path):
    rows = []
    for node, metrics in {"n1": ["a", "b"], "n3": ["c"], "n4": ["d", "e", "f"]}.items():
        for i in range(1, 7):
            rows.append(_row(f"{node}/k{i}", {m: (i % 5) + 1 for m in metrics}))
    rows.append(_row("n1/failed", {}, status="judge_failed"))
    rows.append(_row("n1/cross", {"a": 3}, judge_node="judge_cross"))
    path = tmp_path / "sheet.csv"

    export_sheet(rows, path, n=12, seed=0)

    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    with path.open(encoding="utf-8-sig", newline="") as file:
        table = list(csv.DictReader(file))
    assert list(table[0]) == HEADER
    assert [r["编号"] for r in table] == [str(i) for i in range(1, 13)]
    assert len(table) == 12
    nodes = [r["产物"].split("/")[0] for r in table]
    assert all(nodes.count(n) >= 3 for n in ("n1", "n3", "n4"))
    assert all(r["作品"] == "web" for r in table)
    # 理由列是评委给这个指标的理由和证据
    assert all(r["评委理由"] == f"{r['产物']}的{r['指标']}理由；证据：「原文」" for r in table)
    # 只抽 judge 且正常的行；覆盖到最高分和最低分
    assert not any(r["产物"] in ("n1/failed", "n1/cross") for r in table)
    scores = {int(r["评委分数"]) for r in table}
    assert 1 in scores and 5 in scores
    # 同一个种子，抽样结果相同
    again = tmp_path / "again.csv"
    export_sheet(rows, again, n=12, seed=0)
    assert again.read_bytes() == path.read_bytes()


def test_compare_runs_pairs_by_novel_key_metric():
    a = [_row("n1/x", {"m": 4, "k": 2}), _row("n1/only_a", {"m": 3})]
    b = [
        _row("n1/x", {"m": 5, "k": 2}, judge_node="judge_cross"),
        _row("n1/only_b", {"m": 1}, judge_node="judge_cross"),
        _row("n1/x", {"m": 1}, novel="other", judge_node="judge_cross"),
    ]
    result = compare_runs(a, b)
    assert result.n == 2
    assert result.exact == 0.5
    assert result.within_one == 1.0
    assert result.by_metric == {"n1/m": (1, 0.0, 1.0), "n1/k": (1, 1.0, 1.0)}


def test_import_sheet_reports_bad_rows_in_chinese(tmp_path):
    path = tmp_path / "sheet.csv"
    _write_sheet(
        path,
        [
            ["1", "web", "n1/a", "m", "4", "理由", "否", "4分", "", ""],
            ["", "", "", "", "", "", "", "", "", ""],
            ["2", "web", "n1/b", "m", "3", "理由", "否", "好", "", ""],
            ["3", "web", "n1/c", "m", "3", "理由", "", "", "", ""],
            ["4", "web", "n1/d", "m", "3", "理由", "否", "", "", ""],
            ["5", "web", "n1/e", "m", "3", "理由", "是", "", "是", "2", "多出的列"],
            ["6", "web", "n1/f", "m", "3", "理由", "否", "4.0", "", ""],
        ],
    )
    labels, problems = import_sheet(path)
    assert [(label.key, label.my_score) for label in labels] == [
        ("n1/a", 4),
        ("n1/e", 3),  # 同意且没填：人工分数固定为表格里的评委分数
        ("n1/f", 4),
    ]
    assert labels[1].revise is True and labels[1].revise_count == 2
    assert len(problems) == 3
    assert "第 4 行" in problems[0] and "好" in problems[0]
    assert "第 5 行" in problems[1] and "同意吗" in problems[1]
    assert "第 6 行" in problems[2] and "我的分数" in problems[2]


def test_agree_without_score_fixes_human_score_to_sheet_judge_score(tmp_path):
    # 作者同意的是表格里展示的那个分数：交叉评委给了别的分，不能跟着变成“一致”（I2）
    path = tmp_path / "sheet.csv"
    _write_sheet(path, [["1", "web", "n1/a", "m", "1", "理由", "是", "", "", ""]])
    labels, problems = import_sheet(path)
    assert problems == [] and labels[0].my_score == 1
    rows = [_row("n1/a", {"m": 1}), _row("n1/a", {"m": 5}, judge_node="judge_cross")]
    assert agreement(labels, rows, "judge").exact == 1.0
    cross = agreement(labels, rows, "judge_cross")
    assert (cross.n, cross.exact, cross.within_one) == (1, 0.0, 0.0)
    # 新 variant 里主评委改成 5 分，沿用旧表格也不能算一致
    again = [_row("n1/a", {"m": 5}, variant="v2")]
    assert agreement(labels, again, "judge", variant="v2").exact == 0.0


def test_agree_without_usable_sheet_judge_score_is_excluded(tmp_path):
    path = tmp_path / "sheet.csv"
    _write_sheet(
        path,
        [
            ["1", "web", "n1/a", "m", "", "理由", "是", "", "", ""],
            ["2", "web", "n1/b", "m", "3.5", "理由", "是", "", "", ""],
        ],
    )
    labels, problems = import_sheet(path)
    assert labels == []
    assert len(problems) == 2 and all("评委分数" in p for p in problems)


def test_agreement_exact_and_within_one():
    rows = [_row(f"n1/k{i}", {"m": 4}) for i in range(1, 5)]
    labels = [
        _label("n1/k1", "m", 4),
        _label("n1/k2", "m", 3, agree=False),
        _label("n1/k3", "m", 2, agree=False),
        _label("n1/k4", "m", 4),
    ]
    result = agreement(labels, rows, "judge")
    assert result.n == 4
    assert result.exact == 0.5
    assert result.within_one == 0.75
    assert result.by_metric == {"n1/m": (4, 0.5, 0.75)}


def test_agree_command_prints_three_groups_and_writes_json(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "evalruns" / "nodes_web"
    for node, delta in (("judge", 0), ("judge_cross", 1)):
        append_row(out_dir, _row("n1/a", {"m": 4 - delta}, judge_node=node))
    sheet = tmp_path / "sheet.csv"
    _write_sheet(sheet, [["1", "web", "n1/a", "m", "4", "", "是", "", "", ""]])
    lines: list[str] = []
    argv = ["eval", "agree", "--sheet", str(sheet), "--from", str(out_dir)]
    assert main(argv, out=lines.append) == 0
    data = json.loads((tmp_path / "evalruns/calibration/agreement-frozen.json").read_text("utf-8"))
    groups = {"judge_vs_human", "judge_cross_vs_human", "judge_vs_judge_cross"}
    assert groups <= set(data) and data["variant"] == "frozen"
    assert data["judge_vs_human"]["exact"] == 1.0
    assert data["judge_cross_vs_human"]["within_one"] == 1.0
    assert data["judge_vs_judge_cross"]["exact"] == 0.0


def test_agree_command_skips_group_without_pairs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "evalruns" / "nodes_web"
    append_row(out_dir, _row("n1/a", {"m": 4}))
    sheet = tmp_path / "sheet.csv"
    _write_sheet(sheet, [["1", "web", "n1/a", "m", "4", "", "是", "", "", ""], ["2", "x"]])
    lines: list[str] = []
    argv = ["eval", "agree", "--sheet", str(sheet), "--from", str(out_dir)]
    assert main(argv, out=lines.append) == 0
    text = "\n".join(lines)
    assert "没有可比较的配对" in text and "第 3 行" in text
    data = json.loads((tmp_path / "evalruns/calibration/agreement-frozen.json").read_text("utf-8"))
    assert "judge_vs_human" in data and "judge_cross_vs_human" not in data


def test_variants_are_not_mixed(tmp_path):
    rows = [_row("n1/a", {"m": 4}), _row("n1/a", {"m": 1}, variant="again")]
    path = tmp_path / "sheet.csv"
    export_sheet(rows, path)
    with path.open(encoding="utf-8-sig", newline="") as file:
        table = list(csv.DictReader(file))
    assert [r["评委分数"] for r in table] == ["4"]
    labels = [_label("n1/a", "m", 1, agree=False)]
    assert agreement(labels, rows, "judge").exact == 0.0
    assert agreement(labels, rows, "judge", variant="again").exact == 1.0


def test_duplicate_keys_raise_instead_of_overwriting(tmp_path):
    rows = [_row("n1/a", {"m": 4}), _row("n1/a", {"m": 1}, variant="again")]
    with pytest.raises(ValueError, match="1 组重复.*variant"):
        compare_runs(rows, [_row("n1/a", {"m": 4}, judge_node="judge_cross")])
    with pytest.raises(ValueError, match="重复"):
        agreement([_label("n1/a", "m", 4)], [rows[0], rows[0]], "judge")
    with pytest.raises(ValueError, match="重复"):
        export_sheet([rows[0], rows[0]], tmp_path / "s.csv")


def test_import_sheet_rejects_gbk_and_missing_file(tmp_path):
    gbk = tmp_path / "gbk.csv"
    gbk.write_bytes(",".join(HEADER).encode("gbk") + "\n1,作品,n1/a,m,4,理由,是,,,\n".encode("gbk"))
    with pytest.raises(ValueError, match="CSV UTF-8"):
        import_sheet(gbk)
    with pytest.raises(ValueError, match="找不到表格文件"):
        import_sheet(tmp_path / "none.csv")


def test_import_sheet_reads_spoken_disagreement(tmp_path):
    """设计文档里的口语写法“不同意，我认为是4分”：读成“否”，分数取句子里的数。"""
    path = tmp_path / "sheet.csv"
    _write_sheet(path, [["1", "web", "n1/a", "m", "4", "理由", "不同意，我认为是2分", "", "", ""]])
    labels, problems = import_sheet(path)
    assert problems == []
    assert labels[0].agree is False and labels[0].my_score == 2


def test_import_sheet_keeps_score_when_revision_columns_are_bad(tmp_path):
    """“要改吗”“改几处”写坏了，只报问题，不丢掉这一行的评分。"""
    path = tmp_path / "sheet.csv"
    _write_sheet(path, [["1", "web", "n1/a", "m", "4", "理由", "是", "", "也许", "2处"]])
    labels, problems = import_sheet(path)
    assert [(label.key, label.agree) for label in labels] == [("n1/a", True)]
    assert labels[0].revise is None and labels[0].revise_count is None
    assert len(problems) == 2 and all("第 2 行" in p for p in problems)


def test_import_sheet_warns_when_agree_but_score_differs(tmp_path):
    path = tmp_path / "sheet.csv"
    _write_sheet(path, [["1", "web", "n1/a", "m", "4", "理由", "是", "2", "", ""]])
    labels, problems = import_sheet(path)
    assert labels[0].my_score == 2
    assert len(problems) == 1 and "以「我的分数」为准" in problems[0]


def test_import_sheet_rejects_directory(tmp_path):
    with pytest.raises(ValueError, match="读不了表格文件"):
        import_sheet(tmp_path)


def test_sheet_command_refuses_empty_results(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "evalruns" / "nodes_web"
    append_row(out_dir, _row("n1/a", {"m": 4}, judge_node="judge_cross"))
    lines: list[str] = []
    out = tmp_path / "sheet.csv"
    argv = ["eval", "sheet", "--from", str(out_dir), "--out", str(out)]
    assert main(argv, out=lines.append) != 0
    assert "没有可抽样" in "\n".join(lines) and not out.exists()


def test_agree_command_reports_duplicates_in_chinese(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out_dir = tmp_path / "evalruns" / "nodes_web"
    append_row(out_dir, _row("n1/a", {"m": 4}))
    append_row(out_dir, _row("n1/a", {"m": 3}, variant="frozen"))
    sheet = tmp_path / "sheet.csv"
    _write_sheet(sheet, [["1", "web", "n1/a", "m", "4", "", "是", "", "", ""]])
    lines: list[str] = []
    argv = ["eval", "agree", "--sheet", str(sheet), "--from", str(out_dir)]
    assert main(argv, out=lines.append) != 0
    assert "重复" in "\n".join(lines)


def test_agreement_file_rejects_variant_with_slash():
    """Codex 复查 N1：带斜杠的 variant 会存进子目录、报告漏读，所以直接拒绝。"""
    from novel2storyboard.eval.cli_calibration import agreement_file

    assert agreement_file("v2").name == "agreement-v2.json"
    for bad in ("n5/v2", "a\\b", ".."):
        with pytest.raises(ValueError, match="斜杠"):
            agreement_file(bad)
