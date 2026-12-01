"""冻结后保留生成统计摘要、真实的补齐时长镜头数（I4、I6）。"""

import json

import pytest

from novel2storyboard.eval.evalset import freeze_run
from novel2storyboard.eval.experiments import judge_frozen
from novel2storyboard.eval.genstats import GENERATION_STATS_FILE, generation_stats
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.eval.metrics import node_metrics
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.review import confirm_review1
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import RunStore


def _verdict(key: str) -> str:
    scores = [
        {"metric": m, "score": 4, "reason": "没有明显问题。", "evidence": ["某段原文"]}
        for m in load_rubric(key.split("/", 1)[0]).metrics
    ]
    return json.dumps({"scores": scores}, ensure_ascii=False)


@pytest.fixture
def run_with_duration(fresh_store, config, full_replies, reply_data, source):
    """E01 第 1 场第 2 个镜头的台词念完要 3.5 秒；模型给的时长由参数决定。"""

    def make(duration: float) -> RunStore:
        replies = full_replies()
        board = reply_data("n5_E01")
        board["scenes"][0]["shots"][1]["duration_sec"] = duration
        replies["n5"][0] = json.dumps(board, ensure_ascii=False)
        llm = FakeLLM(replies)
        assert run(fresh_store, llm, config, approve_cost=lambda _: True).stopped_at == "review1"
        assert confirm_review1(fresh_store, source, config).ok
        assert run(fresh_store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
        return fresh_store

    return make


def test_duration_given_by_model_is_not_counted_as_padded(run_with_duration, source, config):
    # 模型自己就给对了 3.5 秒：程序没有补齐，比例是 0，不能因为“恰好等于台词时长”算成补齐（I6）
    store = run_with_duration(3.5)
    stats = generation_stats(store, "n5/E01", "n5/E01")
    assert stats is not None and stats.padded_shots == 0
    metrics = node_metrics(store, "n5/E01", source, config, padded_shots=stats.padded_shots)
    assert metrics["padded_shot_ratio"] == 0.0


def test_duration_padded_by_program_is_counted(run_with_duration, source, config):
    store = run_with_duration(1)  # 1 秒念不完，程序补到 3.5 秒
    stats = generation_stats(store, "n5/E01", "n5/E01")
    assert stats is not None and stats.padded_shots == 1
    metrics = node_metrics(store, "n5/E01", source, config, padded_shots=stats.padded_shots)
    assert metrics["padded_shot_ratio"] == pytest.approx(1 / 9)


def test_padded_ratio_is_omitted_without_model_reply(run_with_duration, source, config):
    # 拿不到原始回复时不输出，不用猜测值代替
    store = run_with_duration(1)
    assert "padded_shot_ratio" not in node_metrics(store, "n5/E01", source, config)
    assert generation_stats(store, "n4/E01", "n4/E01").padded_shots is None  # 剧本没有这一项


def test_frozen_set_keeps_generation_stats_without_conversations(
    run_with_duration, tmp_path, config
):
    store = run_with_duration(1)
    evalset = tmp_path / "evalsets" / "aq"
    freeze_run(store.root, evalset / "run")
    path = evalset / "run" / GENERATION_STATS_FILE
    text = path.read_text(encoding="utf-8")
    assert "messages" not in text and "reply" not in text  # 不含对话内容
    saved = json.loads(text)
    assert saved["n5/E01"]["padded_shots"] == 1 and saved["n5/E01"]["calls"]["attempts"] == 1

    out = tmp_path / "evalruns" / "nodes_aq"
    llm = FakeLLM({"judge": [_verdict("n5/E01")]})
    [row] = judge_frozen(evalset, "aq", out, llm, config, keys=["n5/E01"])
    assert row.calls is not None and row.calls.attempts == 1
    assert row.generation_unit == "n5/E01"
    assert row.metrics["padded_shot_ratio"] == pytest.approx(1 / 9)

    # 旧的冻结目录没有这个文件：调用统计仍为空，补齐比例不输出
    path.unlink()
    llm = FakeLLM({"judge": [_verdict("n5/E01")]})
    [old] = judge_frozen(evalset, "aq", out, llm, config, keys=["n5/E01"], variant="old")
    assert old.calls is None and "padded_shot_ratio" not in old.metrics
