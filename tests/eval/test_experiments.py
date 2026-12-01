import json
from pathlib import Path

import pytest

from novel2storyboard.eval.budget import EVAL_BUDGET, estimate_experiment, spent
from novel2storyboard.eval.evalset import freeze_run
from novel2storyboard.eval.experiments import (
    RESULTS_FILE,
    ExperimentError,
    judge_frozen,
    read_rows,
    rerun_samples,
)
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.llm import FakeLLM, LLMError
from novel2storyboard.pipeline.repair import load_prompt
from novel2storyboard.pipeline.store import RunStore

ROOT = Path(__file__).parents[2]
SAMPLES = """
[[samples]]
key = "n1/ch01"
tags = ["开篇"]

[[samples]]
key = "n4/E01"
tags = ["对白多"]
"""


def _verdict(key: str) -> str:
    metrics = load_rubric(key.split("/", 1)[0]).metrics
    scores = [
        {"metric": m, "score": 4, "reason": "没有明显问题。", "evidence": ["某段原文"]}
        for m in metrics
    ]
    return json.dumps({"scores": scores}, ensure_ascii=False)


def _snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        str(path.relative_to(root)): (path.stat().st_mtime_ns, path.read_bytes())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def evalset(finished, tmp_path) -> Path:
    """由跑完的示例运行目录冻结出的评测集，样本是 n1/ch01 和 n4/E01。"""
    store, _ = finished
    root = tmp_path / "evalsets" / "aq"
    freeze_run(store.root, root / "run")
    (root / "samples.toml").write_text(SAMPLES, encoding="utf-8")
    return root


@pytest.fixture
def out(tmp_path) -> Path:
    return tmp_path / "evalruns" / "exp"


def _rerun_llm(reply_text, times: int = 1) -> FakeLLM:
    return FakeLLM({"n4": [reply_text("n4_E01")] * times, "judge": [_verdict("n4/E01")] * times})


def test_judging_frozen_set_never_writes_into_it(evalset, out, config):
    before = _snapshot(evalset)
    llm = FakeLLM({"judge": [_verdict("n1/ch01"), _verdict("n4/E01")]})
    rows = judge_frozen(evalset, "aq", out, llm, config)
    assert _snapshot(evalset) == before
    assert [(r.key, r.status) for r in rows] == [("n1/ch01", "ok"), ("n4/E01", "ok")]
    assert set(rows[1].scores) == set(load_rubric("n4").metrics)
    assert rows[0].metrics and rows[0].judge_cost > 0
    versions = json.loads((evalset / "run" / "prompt_versions.json").read_text(encoding="utf-8"))
    # 节点评测没有生成：调用统计和 Prompt 版本取冻结时留下的摘要
    assert rows[1].calls is not None and rows[1].calls.attempts == 1
    assert rows[1].prompt_version == versions["n4/E01"]
    # 评委的调用记录单独存放，每次调用一条
    assert len(list((out / "judge" / "aq" / "calls").glob("*.json"))) == 2
    assert read_rows(out) == rows
    assert all(r.experiment == "exp" and r.variant == "frozen" for r in rows)


def test_rerun_skips_completed_rows(evalset, out, config, reply_text):
    first = rerun_samples(
        evalset, "aq", ["n4/E01"], out, _rerun_llm(reply_text), config, variant="v", repeat=1
    )
    assert [r.status for r in first] == ["ok"]
    idle = FakeLLM({})
    again = rerun_samples(evalset, "aq", ["n4/E01"], out, idle, config, variant="v", repeat=1)
    assert again == [] and idle.calls == []
    assert len(read_rows(out)) == 1
    # 节点评测同理：已评过的样本不再请评委
    judge_frozen(
        evalset, "aq", out, FakeLLM({"judge": [_verdict("n4/E01")]}), config, keys=["n4/E01"]
    )
    assert judge_frozen(evalset, "aq", out, idle, config, keys=["n4/E01"]) == []
    assert idle.calls == []


def test_refused_rerun_is_recorded_not_skipped(evalset, out, config, edit_json):
    # 确认审核点 1 之后又改了项目设置：审核点 1 失效，第二段的产物不能重跑
    edit_json(RunStore(evalset / "run"), "settings", lambda d: d.update(max_shot_duration_sec=9))
    llm = FakeLLM({})
    rows = rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=1)
    assert [r.status for r in rows] == ["refused"]
    assert "审核点 1" in rows[0].reason
    assert rows[0].scores == {} and rows[0].judge_cost == 0
    assert llm.calls == []
    assert read_rows(out) == rows
    # 被拒绝也算完成：再跑一次不会重复尝试
    assert rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=1) == []


def test_budget_stops_before_calling(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    old = RunStore(tmp_path / "evalruns" / "earlier" / "aq" / "n4__E01" / "v" / "r1")
    old.record_call("n4/E01", {"kind": "call", "cost": EVAL_BUDGET - 0.001})
    old.record_call("n4/E01", {"kind": "summary", "cost": 0.0})
    assert spent(tmp_path / "evalruns") == pytest.approx(EVAL_BUDGET - 0.001)
    llm, lines = FakeLLM({}), []
    argv = ["eval", "judge", "--set", "aq", "--config", str(ROOT / "n2s.example.toml"), "--yes"]
    assert main(argv, llm=llm, out=lines.append) != 0
    assert llm.calls == []
    assert any("预算" in line and "已停止" in line for line in lines)
    assert not (tmp_path / "evalruns" / "nodes_aq").exists()


def test_cli_judge_prints_quote_and_spent(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    llm = FakeLLM({"judge": [_verdict("n1/ch01"), _verdict("n4/E01")]})
    lines: list[str] = []
    argv = ["eval", "judge", "--set", "aq", "--config", str(ROOT / "n2s.example.toml")]
    assert main(argv, llm=llm, out=lines.append, ask=lambda _: "y") == 0
    assert any("已花费 0.00 元 / 预算 18 元" in line for line in lines)
    assert len(read_rows(tmp_path / "evalruns" / "nodes_aq")) == 2
    assert spent(tmp_path / "evalruns") > 0


def test_cli_declined_quote_calls_nothing(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    llm, lines = FakeLLM({}), []
    argv = ["eval", "rerun", "--set", "aq", "--keys", "n4/E01", "--variant", "v"]
    argv += ["--config", str(ROOT / "n2s.example.toml")]
    main(argv, llm=llm, out=lines.append, ask=lambda _: "n")
    assert llm.calls == []
    assert not (tmp_path / "evalruns" / "rerun_aq" / RESULTS_FILE).exists()


def test_repeats_use_independent_copies(evalset, out, config, reply_text):
    before = _snapshot(evalset)
    llm = _rerun_llm(reply_text, times=2)
    rows = rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=2)
    assert [r.repeat for r in rows] == [1, 2]
    copies = [out / "aq" / "n4__E01" / "v" / f"r{n}" for n in (1, 2)]
    for copy in copies:
        # 每份副本只有自己那一次生成和那一次评委调用
        assert len(list((copy / "calls").glob("n4__E01.*.json"))) == 2  # 一条调用 + 一条小结
        assert len(list((copy / "calls").glob("judge__n4__E01.*.json"))) == 1
    assert all(r.calls is not None and r.calls.attempts == 1 for r in rows)
    assert _snapshot(evalset) == before


def test_prompt_variant_is_recorded(evalset, out, config, reply_text, tmp_path):
    variant = tmp_path / "variants" / "n4_v99"
    variant.mkdir(parents=True)
    _, body = load_prompt("n4")
    (variant / "n4.md").write_text(f"<!-- version: 99 -->\n{body}\n", encoding="utf-8")
    rows = rerun_samples(
        evalset,
        "aq",
        ["n4/E01"],
        out,
        _rerun_llm(reply_text),
        config,
        variant="n4_v99",
        repeat=1,
        prompt_dir=variant,
    )
    assert rows[0].prompt_version == 99
    assert rows[0].calls is not None and rows[0].calls.prompt_version == 99
    assert rows[0].variant == "n4_v99"


def test_generation_failure_interrupts_without_row(evalset, out, config):
    # 网络故障这类临时问题不能记成“无法运行”：那样以后会被当作已完成而永远跳过
    llm = FakeLLM({"n4": [LLMError("网络断了")]})
    with pytest.raises(ExperimentError, match="网络断了"):
        rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=1)
    assert read_rows(out) == []


def test_estimate_counts_reruns_and_judges(evalset, config):
    judge_only = estimate_experiment(evalset, config, judge_keys=["n4/E01"])
    both = estimate_experiment(evalset, config, judge_keys=["n4/E01"], rerun_keys=["n4/E01"])
    assert judge_only.calls == 1 and judge_only.max_cost > 0
    assert both.calls == 2 and both.max_cost > judge_only.max_cost
    assert "评委" in both.detail and "重新生成" in both.detail


def test_cross_judge_reuses_rerun_copy(evalset, out, config, reply_text, tmp_path, monkeypatch):
    first = rerun_samples(
        evalset, "aq", ["n4/E01"], out, _rerun_llm(reply_text), config, variant="v", repeat=1
    )
    copy = out / "aq" / "n4__E01" / "v" / "r1"
    artifact = (copy / "n4" / "E01.json").read_bytes()
    # 命令行的报价里不应再有“重新生成”
    monkeypatch.chdir(tmp_path)
    lines: list[str] = []
    argv = ["eval", "rerun", "--set", "aq", "--keys", "n4/E01", "--variant", "v", "--name", "exp"]
    argv += ["--judge", "judge_cross", "--config", str(ROOT / "n2s.example.toml")]
    llm = FakeLLM({"judge_cross": [_verdict("n4/E01")]})
    assert main(argv, llm=llm, out=lines.append, ask=lambda _: "y") == 0
    assert [node for node, _ in llm.calls] == ["judge_cross"]
    assert not any("重新生成" in line for line in lines)
    assert (copy / "n4" / "E01.json").read_bytes() == artifact
    assert not list(copy.parent.glob("*.interrupted*"))
    assert len(list((copy / "calls").glob("judge_cross__n4__E01.*.json"))) == 1
    cross = [r for r in read_rows(out) if r.judge_node == "judge_cross"]
    assert len(cross) == 1 and cross[0].calls == first[0].calls
    assert cross[0].prompt_version == first[0].prompt_version


def test_judge_failed_keeps_metrics(evalset, out, config):
    bad = json.dumps({"scores": []})
    llm = FakeLLM({"judge": [bad] * (config.max_repair_retries + 1)})
    rows = judge_frozen(evalset, "aq", out, llm, config, keys=["n1/ch01"])
    assert [r.status for r in rows] == ["judge_failed"]
    assert rows[0].scores == {} and rows[0].metrics
    assert "评委" in rows[0].reason and rows[0].judge_cost > 0
    assert rows[0].judge_notes == {}


def test_judged_row_keeps_reason_and_evidence_per_metric(evalset, out, config):
    llm = FakeLLM({"judge": [_verdict("n1/ch01")]})
    rows = judge_frozen(evalset, "aq", out, llm, config, keys=["n1/ch01"])
    metrics = load_rubric("n1").metrics
    assert set(rows[0].judge_notes) == set(metrics)
    assert rows[0].judge_notes[metrics[0]] == "没有明显问题。；证据：「某段原文」"
    # 写进文件再读回来，理由还在
    assert read_rows(out)[0].judge_notes == rows[0].judge_notes


def test_degraded_artifact_is_still_judged(evalset, out, config, edit_json):
    edit_json(RunStore(evalset / "run"), "n4/E01", lambda d: d.update(degraded=True))
    llm = FakeLLM({"judge": [_verdict("n4/E01")]})
    rows = judge_frozen(evalset, "aq", out, llm, config, keys=["n4/E01"])
    assert [r.status for r in rows] == ["degraded"]
    assert set(rows[0].scores) == set(load_rubric("n4").metrics)
    assert "降级" in rows[0].reason


def test_judge_failure_on_degraded_artifact_keeps_degraded_note(evalset, out, config, edit_json):
    edit_json(RunStore(evalset / "run"), "n4/E01", lambda d: d.update(degraded=True))
    bad = json.dumps({"scores": []})
    llm = FakeLLM({"judge": [bad] * (config.max_repair_retries + 1)})
    rows = judge_frozen(evalset, "aq", out, llm, config, keys=["n4/E01"])
    assert [r.status for r in rows] == ["judge_failed"]
    assert "评委" in rows[0].reason and "降级" in rows[0].reason


def test_interrupted_copy_is_moved_aside_and_counted(evalset, out, config, reply_text):
    # 上次生成到一半被打断：副本目录在，结果行没有，调用记录里有真实花掉的钱
    dest = out / "aq" / "n4__E01" / "v" / "r1"
    RunStore(dest).record_call("n4/E01", {"kind": "call", "cost": 0.5})
    rows = rerun_samples(
        evalset, "aq", ["n4/E01"], out, _rerun_llm(reply_text), config, variant="v", repeat=1
    )
    assert [r.status for r in rows] == ["ok"]
    aside = dest.with_name("r1.interrupted1")
    assert (aside / "calls").is_dir()
    assert rows[0].calls is not None and rows[0].calls.attempts == 1  # 新副本不混入旧记录
    assert spent(out.parent) >= 0.5 + rows[0].calls.cost


def test_cli_rejects_repeat_below_one(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    llm, lines = FakeLLM({}), []
    argv = ["eval", "rerun", "--set", "aq", "--keys", "n4/E01", "--variant", "v", "--repeat", "0"]
    argv += ["--config", str(ROOT / "n2s.example.toml"), "--yes"]
    assert main(argv, llm=llm, out=lines.append) != 0
    assert llm.calls == [] and any("--repeat" in line for line in lines)
