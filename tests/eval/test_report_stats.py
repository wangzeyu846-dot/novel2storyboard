"""报告的统计口径：运行波动、作品分开、只平均正常样本、生成过程（I3、I4、I5）。"""

from novel2storyboard.eval.metrics import CallStats
from novel2storyboard.eval.report import build_report_data
from novel2storyboard.eval.results import ResultRow, append_row


def _row(key, *, variant="pipeline", repeat=1, status="ok", scores=None, novel="web", **extra):
    return ResultRow(
        experiment="compare_web",
        novel=novel,
        key=key,
        variant=variant,
        repeat=repeat,
        judge_node="judge",
        status=status,
        reason=None,
        metrics={},
        scores=scores or {},
        calls=extra.pop("calls", None),
        prompt_version=1,
        judge_cost=0.0,
        **extra,
    )


def _calls(attempts=1, exhausted=False, input_tokens=100, output_tokens=50, seconds=2.0):
    return CallStats(
        attempts=attempts,
        exhausted=exhausted,
        cost=0.01,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        seconds=seconds,
        prompt_version=1,
    )


def test_range_is_between_run_means_not_between_samples(tmp_path):
    # 三次运行，每次 E01=1 分、E02=5 分：每次的平均都是 3，运行之间没有波动（I3）
    out = tmp_path / "compare_web"
    for repeat in (1, 2, 3):
        append_row(out, _row("n5/E01", repeat=repeat, scores={"faithful": 1}))
        append_row(out, _row("n5/E02", repeat=repeat, scores={"faithful": 5}))
    text = build_report_data(tmp_path)
    assert (
        "| compare_web | web | judge | pipeline | n5/faithful | 3 | 6 | 3.00 | 3.00～3.00 |" in text
    )
    assert "各次运行的范围" in text and "最小～最大" not in text


def test_novels_are_reported_separately(tmp_path):
    out = tmp_path / "compare_web"
    append_row(out, _row("n5/E01", scores={"faithful": 1}))
    append_row(out, _row("n5/E01", novel="aq", scores={"faithful": 5}))
    text = build_report_data(tmp_path)
    assert (
        "| compare_web | web | judge | pipeline | n5/faithful | 1 | 1 | 1.00 | 1.00～1.00 |" in text
    )
    assert (
        "| compare_web | aq | judge | pipeline | n5/faithful | 1 | 1 | 5.00 | 5.00～5.00 |" in text
    )


def test_quality_means_count_only_ok_rows_on_both_sides(tmp_path):
    # 两边都是 E01 失败、E02 成功：拆节点一方的保底产物评了 1 分，对照组没有产物（I5）
    out = tmp_path / "compare_web"
    append_row(out, _row("n5/E01", status="degraded", scores={"faithful": 1}))
    append_row(out, _row("n5/E02", scores={"faithful": 5}))
    append_row(out, _row("n5/E01", variant="baseline", status="degraded"))
    append_row(out, _row("n5/E02", variant="baseline", scores={"faithful": 5}))
    text = build_report_data(tmp_path)
    for variant in ("pipeline", "baseline"):
        assert f"| compare_web | web | judge | {variant} | n5/faithful | 1 | 1 | 5.00 |" in text
        assert f"| compare_web | web | judge | {variant} | 1 | 0 | 1 | 0 | 50% |" in text
    assert "质量平均只统计正常产出的样本；降级或失败的比例单列" in text


def test_generation_section_counts_each_generation_once(tmp_path):
    # 对照组一次调用产出五个产物：五行共用同一份调用统计，只算一次生成（I4）
    out = tmp_path / "compare_web"
    shared = _calls(attempts=3, input_tokens=900, output_tokens=300, seconds=30.0)
    for key in ("n1/ch01", "n1/ch02", "n1/ch03", "n2/bible_draft", "n3/plan_draft"):
        append_row(
            out, _row(key, variant="baseline", calls=shared, generation_unit="baseline_plan")
        )
    for episode, calls in (("E01", _calls(exhausted=True, attempts=3)), ("E02", _calls())):
        for node in ("n4", "n5"):
            unit = f"baseline_episode/{episode}"
            row = _row(f"{node}/{episode}", variant="baseline", calls=calls, generation_unit=unit)
            append_row(out, row)
    append_row(out, _row("n5/E01", calls=_calls(attempts=2, seconds=7.0), generation_unit="n5/E01"))
    text = build_report_data(tmp_path)
    section = text.split("## 生成过程", 1)[1].split("\n## ", 1)[0]
    assert (
        "| compare_web | web | baseline | baseline_plan | 1 | 0% | 2.00 | 0% | 900 | 300 | 30.0 |"
        in section
    )
    assert "| compare_web | web | baseline | baseline_episode | 2 | 50% | 1.00 | 50% |" in section
    assert "| compare_web | web | pipeline | n5 | 1 | 0% | 1.00 | 0% | 100 | 50 | 7.0 |" in section
    assert "按生成单元去重" in section
