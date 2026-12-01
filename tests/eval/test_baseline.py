import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from novel2storyboard.eval.baseline import run_baseline
from novel2storyboard.eval.budget import EVAL_BUDGET
from novel2storyboard.eval.compare import judge_side, run_pipeline_side
from novel2storyboard.eval.judge import load_rubric
from novel2storyboard.eval.results import read_rows
from novel2storyboard.pipeline.cli import main
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.schema import EpisodeDocument

ROOT = Path(__file__).parents[2]
NOVEL = ROOT / "tests" / "fixtures" / "pipeline" / "novel_3ch.txt"
STAGE1 = ["n1/ch01", "n1/ch02", "n1/ch03", "n2/bible_draft", "n3/plan_draft"]


def _verdict(key: str) -> str:
    metrics = load_rubric(key.split("/", 1)[0]).metrics
    scores = [
        {"metric": m, "score": 4, "reason": "没有明显问题。", "evidence": ["某段原文"]}
        for m in metrics
    ]
    return json.dumps({"scores": scores}, ensure_ascii=False)


def _verdicts(keys: list[str]) -> list[str]:
    return [_verdict(key) for key in keys]


def _all_keys(episodes: list[str]) -> list[str]:
    return STAGE1 + [f"{node}/{e}" for e in episodes for node in ("n4", "n5")]


@pytest.fixture
def plan_reply(reply_data) -> str:
    """把拆节点一方 N1～N3 的示例回复拼成对照组第一步的一次回复。"""
    data = {
        "chapters": [reply_data(f"n1_ch{n:02d}") for n in (1, 2, 3)],
        "bible": reply_data("n2"),
        "plan": reply_data("n3"),
    }
    return json.dumps(data, ensure_ascii=False)


@pytest.fixture
def episode_reply(reply_data):
    def make(episode_id: str, storyboard: dict | None = None) -> str:
        data = {
            "script": reply_data(f"n4_{episode_id}"),
            "storyboard": storyboard or reply_data(f"n5_{episode_id}"),
        }
        return json.dumps(data, ensure_ascii=False)

    return make


def _artifacts(store: RunStore) -> list[str]:
    return [key for key in store.keys("") if not key.endswith(".pristine")]


def test_baseline_plan_reply_writes_same_keys_as_pipeline(
    tmp_path, config, full_replies, plan_reply, episode_reply
):
    pipeline = run_pipeline_side(NOVEL, tmp_path / "p", FakeLLM(full_replies()), config, 2)
    replies = {
        "baseline_plan": [plan_reply],
        "baseline_episode": [episode_reply("E01"), episode_reply("E02")],
    }
    llm = FakeLLM(replies)
    baseline = run_baseline(NOVEL, tmp_path / "b", llm, config, 2)
    assert [node for node, _ in llm.calls] == ["baseline_plan", *["baseline_episode"] * 2]
    assert _artifacts(baseline) == _artifacts(pipeline)
    # 同样的模型回复经过同一套组装程序：两边写出的产物逐字相同，评委看到的材料也就相同
    for key in _artifacts(pipeline):
        assert baseline.read_text(key) == pipeline.read_text(key), key
    assert review1_is_current(baseline)


def test_baseline_episode_line_ids_follow_rule(
    tmp_path, config, plan_reply, episode_reply, reply_data
):
    # 分镜漏掉集号前缀（L001 而不是 E01-L001）：引用不上剧本行，要反馈重试
    wrong = json.loads(json.dumps(reply_data("n5_E01")).replace('"E01-L', '"L'))
    llm = FakeLLM(
        {
            "baseline_plan": [plan_reply],
            "baseline_episode": [episode_reply("E01", wrong), episode_reply("E01")],
        }
    )
    store = run_baseline(NOVEL, tmp_path / "b", llm, config, 1)
    assert [node for node, _ in llm.calls] == ["baseline_plan", *["baseline_episode"] * 2]
    feedback = llm.calls[2][1][-1]["content"]
    assert "剧本里没有 L001 这一行" in feedback
    script = store.read("n4/E01", Script)
    line_ids = [line.line_id for line in script.all_lines()]
    assert line_ids == [f"E01-L{n:03d}" for n in range(1, len(line_ids) + 1)]
    document = store.read("n5/E01", EpisodeDocument)
    spoken = [d.text for s in document.episode.scenes for shot in s.shots for d in shot.dialogues]
    assert spoken == [line.text for line in script.spoken_lines()]
    assert not store.exists("n4/E02")  # 只生成前 episodes 集


def test_baseline_exhausted_is_degraded_not_written(tmp_path, config, plan_reply, episode_reply):
    attempts = config.max_repair_retries + 1
    judged = _all_keys(["E02"])
    llm = FakeLLM(
        {
            "baseline_plan": [plan_reply],
            "baseline_episode": ["这不是 JSON"] * attempts + [episode_reply("E02")],
            "judge": _verdicts(judged),
        }
    )
    out = tmp_path / "evalruns" / "exp"
    store = run_baseline(NOVEL, out / "web" / "baseline" / "r1", llm, config, 2)
    assert not store.exists("n4/E01") and not store.exists("n5/E01")
    assert store.exists("n5/E02")

    rows = judge_side(store, out, "web", "baseline", 1, llm, config, episodes=2)
    assert [r.key for r in rows] == _all_keys(["E01", "E02"])
    by_key = {r.key: r for r in rows}
    for key in ("n4/E01", "n5/E01"):
        row = by_key[key]
        assert row.status == "degraded" and "不写产物" in row.reason
        assert row.scores == {} and row.judge_cost == 0
        assert row.calls.exhausted and row.calls.attempts == attempts
    assert all(by_key[key].status == "ok" for key in judged)
    assert [node for node, _ in llm.calls].count("judge") == len(judged)
    assert read_rows(out) == rows


def test_baseline_first_step_exhausted_degrades_everything(tmp_path, config):
    attempts = config.max_repair_retries + 1
    llm = FakeLLM({"baseline_plan": ["{}"] * attempts})
    out = tmp_path / "evalruns" / "exp"
    store = run_baseline(NOVEL, out / "web" / "baseline" / "r1", llm, config, 2)
    rows = judge_side(store, out, "web", "baseline", 1, llm, config, episodes=2)
    assert [r.key for r in rows] == _all_keys(["E01", "E02"])
    assert all(r.status == "degraded" and not store.exists(r.key) for r in rows)
    assert "judge" not in [node for node, _ in llm.calls]


def test_pipeline_side_auto_confirms_review1(tmp_path, config, full_replies):
    store = run_pipeline_side(NOVEL, tmp_path / "p", FakeLLM(full_replies()), config, 1)
    assert review1_is_current(store)
    assert store.exists("n4/E01") and store.exists("n5/E01")
    assert not store.exists("n4/E02") and not store.exists("n5/E02")


@pytest.fixture
def novel_file(tmp_path, monkeypatch) -> Path:
    """评测素材放在 evalsets/web/novel.txt：作品名取所在目录名 web。"""
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "evalsets" / "web" / "novel.txt"
    path.parent.mkdir(parents=True)
    shutil.copy(NOVEL, path)
    return path


def _compare_argv(novel: Path) -> list[str]:
    argv = ["eval", "compare", "--source", str(novel), "--repeat", "1", "--episodes", "2"]
    return [*argv, "--config", str(ROOT / "n2s.example.toml")]


def test_cli_compare_runs_both_sides_then_skips(
    novel_file, tmp_path, full_replies, plan_reply, episode_reply
):
    keys = _all_keys(["E01", "E02"])
    replies = {
        **full_replies(),
        "baseline_plan": [plan_reply],
        "baseline_episode": [episode_reply("E01"), episode_reply("E02")],
        "judge": _verdicts(keys) * 2,
    }
    lines: list[str] = []
    assert (
        main(_compare_argv(novel_file), llm=FakeLLM(replies), out=lines.append, ask=lambda _: "y")
        == 0
    )
    assert any("已花费 0.00 元 / 预算 18 元" in line for line in lines)
    out = tmp_path / "evalruns" / "compare_web"
    rows = read_rows(out)
    assert Counter((r.variant, r.status) for r in rows) == {
        ("pipeline", "ok"): 9,
        ("baseline", "ok"): 9,
    }
    assert (out / "web" / "baseline" / "r1" / "n5" / "E02.json").is_file()
    assert (out / "web" / "pipeline" / "r1" / "n5" / "E02.json").is_file()
    baseline = {r.key: r for r in rows if r.variant == "baseline"}
    # 对照组一次调用生成多个产物：这些产物的调用统计都是那一次调用的
    assert baseline["n1/ch01"].calls == baseline["n3/plan_draft"].calls
    assert baseline["n1/ch01"].prompt_version == 1
    # 报告按生成单元去重；对照组的分镜从“剧本 + 分镜”的一次回复里取模型给的时长
    assert baseline["n1/ch01"].generation_unit == "baseline_plan"
    assert baseline["n5/E01"].generation_unit == "baseline_episode/E01"
    pipeline = {r.key: r for r in rows if r.variant == "pipeline"}
    for side in (baseline, pipeline):
        assert side["n5/E01"].metrics["padded_shot_ratio"] == 0.0

    idle = FakeLLM({})
    assert main(_compare_argv(novel_file), llm=idle, out=lines.append, ask=lambda _: "y") == 0
    assert idle.calls == []


def test_cli_compare_stops_over_budget(novel_file, tmp_path):
    old = RunStore(tmp_path / "evalruns" / "earlier" / "x")
    old.record_call("n4/E01", {"kind": "call", "cost": EVAL_BUDGET - 0.001})
    llm, lines = FakeLLM({}), []
    assert main([*_compare_argv(novel_file), "--yes"], llm=llm, out=lines.append) != 0
    assert llm.calls == []
    assert any("预算" in line and "已停止" in line for line in lines)
    assert not (tmp_path / "evalruns" / "compare_web").exists()


def test_compare_judge_failure_after_generation_resumes_by_judging_only(
    tmp_path, config, full_replies, plan_reply, episode_reply
):
    # 整次运行已生成、第一条评委调用断网：恢复时两边都不重新生成（I1）
    from novel2storyboard.eval.compare import run_compare
    from novel2storyboard.pipeline.llm import LLMError

    out = tmp_path / "evalruns" / "exp"
    keys = _all_keys(["E01", "E02"])
    first = FakeLLM({**full_replies(), "judge": [LLMError("网络断了")]})
    with pytest.raises(LLMError):
        run_compare(NOVEL, "web", out, first, config, repeat=1, episodes=2)
    pipeline = out / "web" / "pipeline" / "r1"
    board = (pipeline / "n5" / "E02.json").read_bytes()
    replies = {
        "baseline_plan": [plan_reply],
        "baseline_episode": [episode_reply("E01"), episode_reply("E02")],
        "judge": _verdicts(keys) * 2,
    }
    again = FakeLLM(replies)
    rows = run_compare(NOVEL, "web", out, again, config, repeat=1, episodes=2)
    nodes = [node for node, _ in again.calls]
    assert not {"n1", "n2", "n3", "n4", "n5"} & set(nodes)  # 拆节点一方只补评委
    assert nodes.count("judge") == 2 * len(keys)
    assert (pipeline / "n5" / "E02.json").read_bytes() == board
    assert not list(pipeline.parent.glob("*.interrupted*"))
    assert Counter((r.variant, r.status) for r in rows) == {
        ("pipeline", "ok"): 9,
        ("baseline", "ok"): 9,
    }
    # 再恢复一次：什么都不用做
    idle = FakeLLM({})
    assert run_compare(NOVEL, "web", out, idle, config, repeat=1, episodes=2) == []
    assert idle.calls == []


def test_cli_compare_cost_cap_covers_whole_pipeline_run(novel_file, tmp_path, full_replies):
    # 拆节点一方同一次完整运行的 run、rerun 共用一个单次费用上限（I11）：
    # 第一段约 0.29 元，生成 E01 后累计就超过上限 0.34 元，之后不能再发起 E02 的调用
    # （剧本和分镜的 Prompt 因 ADR-023 变长，上限从 0.324781 调到 0.34）
    text = (ROOT / "n2s.example.toml").read_text(encoding="utf-8")
    capped = tmp_path / "capped.toml"
    capped.write_text(
        text.replace("max_cost_per_run = 10.0", "max_cost_per_run = 0.34"), encoding="utf-8"
    )
    argv = [*_compare_argv(novel_file)[:-2], "--config", str(capped), "--yes"]
    llm, lines = FakeLLM(full_replies()), []
    assert main(argv, llm=llm, out=lines.append) != 0
    # E01 的分镜生成前累计约 0.325 元、之后约 0.38 元：E02 的剧本和分镜一次都没调用
    assert [node for node, _ in llm.calls] == ["n1", "n1", "n1", "n2", "n3", "n4", "n5"]
    assert any("n4/E02" in line and "单次运行的费用上限" in line for line in lines)
