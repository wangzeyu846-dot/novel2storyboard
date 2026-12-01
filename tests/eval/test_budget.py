"""评测预算：按预计费用放行，运行中累计花费到预算就停（用户决定，2026-11-18）。"""

from pathlib import Path

import pytest

from novel2storyboard.eval.budget import EVAL_BUDGET, EvalBudgetGuard, estimate_experiment
from novel2storyboard.eval.evalset import freeze_run
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.cost import BudgetExceeded
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.store import RunStore

ROOT = Path(__file__).parents[2]
KEYS = ["n1/ch01", "n4/E01"]
SAMPLES = "".join(f'[[samples]]\nkey = "{key}"\ntags = []\n\n' for key in KEYS)


@pytest.fixture
def evalset(finished, tmp_path) -> Path:
    store, _ = finished
    root = tmp_path / "evalsets" / "aq"
    freeze_run(store.root, root / "run")
    (root / "samples.toml").write_text(SAMPLES, encoding="utf-8")
    return root


def _verdict(key: str) -> str:
    metrics = load_rubric(key.split("/", 1)[0]).metrics
    items = ",".join(
        f'{{"metric": "{m}", "score": 4, "reason": "理由", "evidence": ["片段"]}}' for m in metrics
    )
    return f'{{"scores": [{items}]}}'


def _spend(tmp_path: Path, cost: float) -> None:
    old = RunStore(tmp_path / "evalruns" / "earlier" / "aq" / "n4__E01" / "v" / "r1")
    old.record_call("n4/E01", {"kind": "call", "cost": cost})


def test_estimate_has_expected_below_worst(evalset):
    config = load_config(ROOT / "n2s.example.toml")
    estimate = estimate_experiment(evalset, config, judge_keys=KEYS)
    assert 0 < estimate.expected_cost < estimate.max_cost


def test_gate_lets_through_when_expected_fits_though_worst_does_not(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = load_config(ROOT / "n2s.example.toml")
    estimate = estimate_experiment(evalset, config, judge_keys=KEYS)
    # 已花费落在“预计放得下、最坏放不下”的区间
    _spend(tmp_path, EVAL_BUDGET - (estimate.expected_cost + estimate.max_cost) / 2)
    llm, lines = FakeLLM({"judge": [_verdict(k) for k in KEYS]}), []
    argv = ["eval", "judge", "--set", "aq", "--config", str(ROOT / "n2s.example.toml"), "--yes"]
    assert main(argv, llm=llm, out=lines.append) == 0
    assert len(llm.calls) == 2
    text = "\n".join(lines)
    assert "预计约" in text and "最坏" in text


def test_gate_stops_when_expected_does_not_fit(evalset, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    _spend(tmp_path, EVAL_BUDGET - 0.0001)
    llm, lines = FakeLLM({}), []
    argv = ["eval", "judge", "--set", "aq", "--config", str(ROOT / "n2s.example.toml"), "--yes"]
    assert main(argv, llm=llm, out=lines.append) != 0
    assert llm.calls == []
    assert any("预计" in line and "已停止" in line for line in lines)


def test_guard_stops_before_the_call_after_budget_is_reached():
    config = load_config(ROOT / "n2s.example.toml")
    inner = FakeLLM({"judge": ["很长的回复" * 100, "第二次"]})
    guard = EvalBudgetGuard(inner, config, already=EVAL_BUDGET - 1e-9)
    guard.complete("judge", [{"role": "user", "content": "评一下"}])  # 还没到预算，放行
    with pytest.raises(BudgetExceeded, match="评测预算"):
        guard.complete("judge", [{"role": "user", "content": "再评一下"}])
    assert len(inner.calls) == 1  # 第二次在调用之前就停了，不会有花了钱却没记账的调用
