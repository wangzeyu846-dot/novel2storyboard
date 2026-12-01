"""生成完成、评委还没评完就被打断：恢复时复用副本，只补评委，不重复付费生成（I1）。

对照实验的同类情形见 test_baseline.py。
"""

import json
from pathlib import Path

import pytest

from novel2storyboard.eval.evalset import freeze_run
from novel2storyboard.eval.experiments import read_rows, rerun_samples
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.llm import FakeLLM, LLMError

ROOT = Path(__file__).parents[2]


def _verdict(key: str) -> str:
    metrics = load_rubric(key.split("/", 1)[0]).metrics
    scores = [
        {"metric": m, "score": 4, "reason": "没有明显问题。", "evidence": ["某段原文"]}
        for m in metrics
    ]
    return json.dumps({"scores": scores}, ensure_ascii=False)


@pytest.fixture
def evalset(finished, tmp_path) -> Path:
    store, _ = finished
    root = tmp_path / "evalsets" / "aq"
    freeze_run(store.root, root / "run")
    (root / "samples.toml").write_text('[[samples]]\nkey = "n4/E01"\ntags = []\n', encoding="utf-8")
    return root


@pytest.fixture
def out(tmp_path) -> Path:
    return tmp_path / "evalruns" / "exp"


def test_judge_failure_after_generation_resumes_by_judging_only(evalset, out, config, reply_text):
    # 生成已完成、紧接着的评委调用断网：恢复时复用副本，只补评委，不重复付费生成（I1）
    llm = FakeLLM({"n4": [reply_text("n4_E01")], "judge": [LLMError("网络断了")]})
    with pytest.raises(LLMError):
        rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=1)
    assert read_rows(out) == []
    copy = out / "aq" / "n4__E01" / "v" / "r1"
    artifact = (copy / "n4" / "E01.json").read_bytes()
    again = FakeLLM({"judge": [_verdict("n4/E01")]})
    rows = rerun_samples(evalset, "aq", ["n4/E01"], out, again, config, variant="v", repeat=1)
    assert [node for node, _ in again.calls] == ["judge"]
    assert [r.status for r in rows] == ["ok"]
    assert (copy / "n4" / "E01.json").read_bytes() == artifact
    assert not list(copy.parent.glob("*.interrupted*"))
    assert rows[0].calls is not None and rows[0].calls.attempts == 1


def test_cli_quote_skips_generation_that_already_finished(
    evalset, tmp_path, monkeypatch, config, reply_text
):
    out = tmp_path / "evalruns" / "exp"
    llm = FakeLLM({"n4": [reply_text("n4_E01")], "judge": [LLMError("网络断了")]})
    with pytest.raises(LLMError):
        rerun_samples(evalset, "aq", ["n4/E01"], out, llm, config, variant="v", repeat=1)
    monkeypatch.chdir(tmp_path)
    lines: list[str] = []
    argv = ["eval", "rerun", "--set", "aq", "--keys", "n4/E01", "--variant", "v", "--name", "exp"]
    argv += ["--config", str(ROOT / "n2s.example.toml")]
    again = FakeLLM({"judge": [_verdict("n4/E01")]})
    assert main(argv, llm=again, out=lines.append, ask=lambda _: "y") == 0
    assert not any("重新生成" in line for line in lines)
    assert [node for node, _ in again.calls] == ["judge"]
