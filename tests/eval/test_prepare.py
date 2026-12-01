"""冻结前的补生成（n2s eval prepare）和千问冒烟的费用入账（I8），以及超预算提示（M2）。"""

import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from novel2storyboard.eval.budget import EVAL_BUDGET, spent
from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.llm import FakeLLM, LLMResponse
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import RunStore

ROOT = Path(__file__).parents[2]
NOVEL = ROOT / "tests" / "fixtures" / "pipeline" / "novel_3ch.txt"
CONFIG = str(ROOT / "n2s.example.toml")


def _ledger(tmp_path: Path, name: str = "aq_a") -> list[dict]:
    calls = tmp_path / "evalruns" / "prep" / name / "calls"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(calls.glob("*.json"))]


def _prepare(*extra: str) -> list[str]:
    return ["eval", "prepare", "--run", "runs/aq_a", "--config", CONFIG, *extra]


def test_prepare_from_source_books_each_call_once(tmp_path, monkeypatch, full_replies):
    monkeypatch.chdir(tmp_path)
    llm, lines = FakeLLM(full_replies()), []
    argv = _prepare("--source", str(NOVEL), "--episodes", "2", "--yes")
    assert main(argv, llm=llm, out=lines.append) == 0
    store = RunStore(tmp_path / "runs" / "aq_a")
    assert store.exists("n5/E01") and store.exists("n5/E02")
    ledger = _ledger(tmp_path)
    assert len(ledger) == len(llm.calls) == 9
    # 精简记录：只有费用相关的字段，不含对话
    assert all(r["kind"] == "call" and "messages" not in r and "reply" not in r for r in ledger)
    assert {r["node"] for r in ledger} == {"n1", "n2", "n3", "n4", "n5"}
    assert spent(tmp_path / "evalruns") == pytest.approx(store.total_cost())
    # 再跑一次：都齐了，不调用模型，也不再入账
    idle, lines = FakeLLM({}), []
    assert main(_prepare("--episodes", "2", "--yes"), llm=idle, out=lines.append) == 0
    assert idle.calls == [] and len(_ledger(tmp_path)) == 9
    assert any("不需要调用模型" in line for line in lines)


def test_prepare_does_not_book_earlier_calls(
    tmp_path, monkeypatch, full_replies, reply_text, config
):
    # 运行目录里以前跑到审核点 1 的调用不是这一阶段花的钱，不进账
    monkeypatch.chdir(tmp_path)
    assert main(["new", str(NOVEL), "--run", "runs/aq_a"], out=lambda _: None) == 0
    store = RunStore(tmp_path / "runs" / "aq_a")
    history = FakeLLM(full_replies())
    assert run(store, history, config, approve_cost=lambda _: True).stopped_at == "review1"
    before = store.total_cost()
    llm, lines = FakeLLM({"n4": [reply_text("n4_E01")], "n5": [reply_text("n5_E01")]}), []
    assert main(_prepare("--episodes", "1"), llm=llm, out=lines.append, ask=lambda _: "y") == 0
    assert [node for node, _ in llm.calls] == ["n4", "n5"]  # 审核点 1 直接确认，只补 E01
    assert len(_ledger(tmp_path)) == 2
    assert spent(tmp_path / "evalruns") == pytest.approx(store.total_cost() - before)


def test_prepare_regenerates_stale_episodes_within_range(
    tmp_path, monkeypatch, full_replies, reply_text
):
    """过期的剧本和分镜和当前分集计划对不上，冻结进评测集会冤枉流水线，所以也要重新生成。"""
    monkeypatch.chdir(tmp_path)
    argv = _prepare("--source", str(NOVEL), "--episodes", "2", "--yes")
    assert main(argv, llm=FakeLLM(full_replies()), out=lambda _: None) == 0
    # 改一个会进入剧本输入的目标参数，E01、E02 的剧本（以及随后的分镜）都过期
    changed = tmp_path / "n2s.toml"
    text = Path(CONFIG).read_text(encoding="utf-8")
    changed.write_text(
        text.replace("dialogue_chars = [150, 250]", "dialogue_chars = [160, 260]"), encoding="utf-8"
    )
    # 重新生成的剧本和原来不一样（改一句动作描写），同一集的分镜就随之过期，要接着重做
    script = reply_text("n4_E01").replace("肩上还带着雨水", "肩上还带着几滴雨水")
    llm, lines = FakeLLM({"n4": [script], "n5": [reply_text("n5_E01")]}), []
    argv = ["eval", "prepare", "--run", "runs/aq_a", "--config", str(changed), "--episodes", "1"]
    assert main(argv + ["--yes"], llm=llm, out=lines.append) == 0
    # 只重做范围内的 E01：先剧本，再分镜
    assert [node for node, _ in llm.calls] == ["n4", "n5"]
    store = RunStore(tmp_path / "runs" / "aq_a")
    assert not store.state("n4/E01").stale_reason and not store.state("n5/E01").stale_reason
    assert len(_ledger(tmp_path)) == 9 + 2


def test_prepare_redoes_degraded_stage1_draft(
    tmp_path, monkeypatch, full_replies, reply_text, config
):
    """分集计划重试用尽、降级成保底模板时，审核点 1 没法自动确认；prepare 要重做它（devlog #45）。"""
    monkeypatch.chdir(tmp_path)
    assert main(["new", str(NOVEL), "--run", "runs/aq_a"], out=lambda _: None) == 0
    store = RunStore(tmp_path / "runs" / "aq_a")
    replies = full_replies()
    replies["n3"] = ["{}"] * (config.max_repair_retries + 1)  # 每次都不合格
    assert run(store, FakeLLM(replies), config, approve_cost=lambda _: True).stopped_at == "review1"
    assert store.state("n3/plan_draft").degraded
    llm = FakeLLM(
        {"n3": [reply_text("n3")], "n4": [reply_text("n4_E01")], "n5": [reply_text("n5_E01")]}
    )
    lines: list[str] = []
    assert main(_prepare("--episodes", "1", "--yes"), llm=llm, out=lines.append) == 0
    assert [node for node, _ in llm.calls] == ["n3", "n4", "n5"]
    assert not store.state("n3/plan_draft").degraded
    assert len(_ledger(tmp_path)) == 3  # 重做的费用也记进评测预算


def test_prepare_stops_if_redone_draft_degrades_again(tmp_path, monkeypatch, full_replies, config):
    """重做一次仍然降级就停下说明，不反复花钱。"""
    monkeypatch.chdir(tmp_path)
    assert main(["new", str(NOVEL), "--run", "runs/aq_a"], out=lambda _: None) == 0
    store = RunStore(tmp_path / "runs" / "aq_a")
    replies = full_replies()
    attempts = config.max_repair_retries + 1
    replies["n3"] = ["{}"] * attempts
    run(store, FakeLLM(replies), config, approve_cost=lambda _: True)
    llm, lines = FakeLLM({"n3": ["{}"] * attempts}), []
    assert main(_prepare("--episodes", "1", "--yes"), llm=llm, out=lines.append) == 1
    assert [node for node, _ in llm.calls] == ["n3"] * attempts
    assert any("降级" in line for line in lines)


def test_prepare_over_budget_calls_nothing(tmp_path, monkeypatch, full_replies):
    monkeypatch.chdir(tmp_path)
    old = RunStore(tmp_path / "evalruns" / "earlier")
    old.record_call("n4/E01", {"kind": "call", "cost": EVAL_BUDGET - 0.001})
    llm, lines = FakeLLM(full_replies()), []
    argv = _prepare("--source", str(NOVEL), "--episodes", "2", "--yes")
    assert main(argv, llm=llm, out=lines.append) == 1
    assert llm.calls == [] and _ledger(tmp_path) == []
    text = "\n".join(lines)
    assert "已停止" in text and "--episodes" in text and "--keys" not in text


def test_prepare_refuses_run_dir_inside_evalruns(tmp_path, monkeypatch):
    # 放在 evalruns/ 下，运行目录自己的完整记录会和精简记录各算一遍
    monkeypatch.chdir(tmp_path)
    llm, lines = FakeLLM({}), []
    argv = ["eval", "prepare", "--run", "evalruns/x", "--source", str(NOVEL), "--config", CONFIG]
    assert main(argv, llm=llm, out=lines.append) == 1
    assert llm.calls == [] and any("evalruns" in line for line in lines)


def test_smoke_qwen_books_its_call(tmp_path, monkeypatch, capsys):
    shutil.copy(ROOT / "n2s.example.toml", tmp_path / "n2s.toml")
    spec = importlib.util.spec_from_file_location("smoke_qwen", ROOT / "scripts" / "smoke_qwen.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    class FakeClient:  # 不联网：替换脚本里的真实客户端
        def __init__(self, config, env):
            pass

        def complete(self, node, messages):
            return LLMResponse('{"ok": true}', 30, 6, "qwen-fake", 0.1)

    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "OpenAICompatClient", FakeClient)
    monkeypatch.setattr(sys, "argv", ["smoke_qwen.py", "--yes"])
    assert module.main() == 0
    calls = list((tmp_path / "evalruns" / "smoke" / "calls").glob("*.json"))
    assert len(calls) == 1
    record = json.loads(calls[0].read_text(encoding="utf-8"))
    assert record["kind"] == "call" and record["node"] == "judge_cross"
    assert record["cost"] > 0 and record["model"] == "qwen-fake" and "messages" not in record
    assert spent(tmp_path / "evalruns") == pytest.approx(record["cost"])


def test_smoke_qwen_stops_before_calling_when_budget_is_used_up(tmp_path, monkeypatch, capsys):
    """评测预算已经花满时，冒烟脚本不能再调用模型，也不能新增记账（Codex 复查 I8 残留）。"""
    shutil.copy(ROOT / "n2s.example.toml", tmp_path / "n2s.toml")
    RunStore(tmp_path / "evalruns" / "earlier").record_call(
        "n4/E01", {"kind": "call", "cost": EVAL_BUDGET}
    )
    spec = importlib.util.spec_from_file_location("smoke_qwen", ROOT / "scripts" / "smoke_qwen.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls: list[str] = []

    class FakeClient:
        def __init__(self, config, env):
            pass

        def complete(self, node, messages):
            calls.append(node)
            return LLMResponse('{"ok": true}', 30, 6, "qwen-fake", 0.1)

    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "OpenAICompatClient", FakeClient)
    monkeypatch.setattr(sys, "argv", ["smoke_qwen.py", "--yes"])
    assert module.main() != 0
    assert calls == []
    assert not (tmp_path / "evalruns" / "smoke").exists()
    assert "预算" in capsys.readouterr().out
    assert spent(tmp_path / "evalruns") == pytest.approx(EVAL_BUDGET)


def test_over_budget_hint_fits_each_command(tmp_path, monkeypatch):
    # compare 没有 --keys，提示不能叫作者去用它（M2）
    monkeypatch.chdir(tmp_path)
    RunStore(tmp_path / "evalruns" / "earlier").record_call(
        "n4/E01", {"kind": "call", "cost": EVAL_BUDGET}
    )
    novel = tmp_path / "evalsets" / "web" / "novel.txt"
    novel.parent.mkdir(parents=True)
    shutil.copy(NOVEL, novel)
    lines: list[str] = []
    argv = ["eval", "compare", "--source", str(novel), "--config", CONFIG, "--yes"]
    assert main(argv, llm=FakeLLM({}), out=lines.append) == 1
    text = "\n".join(lines)
    assert "--keys" not in text and "--repeat" in text
