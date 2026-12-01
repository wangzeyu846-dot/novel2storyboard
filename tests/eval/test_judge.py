import json

import pytest

from novel2storyboard.eval.judge import load_rubric, run_judge
from novel2storyboard.eval.materials import judge_materials
from novel2storyboard.pipeline.llm import FakeLLM

EXPECTED_METRICS = {
    "n1": ["accuracy", "completeness"],
    "n2": ["basis_honesty"],
    "n3": ["selection", "hook_concrete", "hook_boundary", "synopsis_facts"],
    "n4": ["faithful", "playable", "narration"],
    "n5": ["one_beat", "drawable", "faithful"],
}


def _verdict(metrics: list[str], score: int = 4) -> str:
    scores = [
        {"metric": m, "score": score, "reason": "没有明显问题。", "evidence": ["某段原文"]}
        for m in metrics
    ]
    return json.dumps({"scores": scores}, ensure_ascii=False)


@pytest.mark.parametrize("node", sorted(EXPECTED_METRICS))
def test_load_rubric_lists_metrics(node):
    rubric = load_rubric(node)
    assert rubric.node == node
    assert rubric.version >= 1
    assert rubric.metrics == EXPECTED_METRICS[node]
    # 评分卡全文要原样交给评委，版本号那一行不属于正文
    assert "version" not in rubric.text.splitlines()[0]
    for metric in rubric.metrics:
        assert f"## {metric}：" in rubric.text


# ---- 评委输出必须恰好覆盖评分卡的指标 ----

_N1 = EXPECTED_METRICS["n1"]
_BAD_REPLIES = {
    "少一个指标": (_verdict(_N1[:1]), "completeness"),
    "多一个指标": (_verdict([*_N1, "fluency"]), "fluency"),
    "指标重复": (_verdict([*_N1, _N1[0]]), "accuracy"),
    "分数为 6": (_verdict(_N1, score=6), "小于或等于 5"),
}


@pytest.mark.parametrize("case", sorted(_BAD_REPLIES))
def test_bad_verdict_is_fed_back_and_retried(finished, source, config, case):
    store, _ = finished
    bad, mentioned = _BAD_REPLIES[case]
    llm = FakeLLM({"judge": [bad, _verdict(_N1)]})
    verdict, outcome = run_judge(store, source, "n1/ch01", llm, config)
    assert verdict is not None
    assert [s.metric for s in verdict.scores] == _N1
    assert len(outcome.attempts) == 2 and not outcome.exhausted
    feedback = llm.calls[1][1][-1]["content"]
    assert mentioned in feedback


def test_verdict_must_cover_exactly_the_rubric_metrics(finished, source, config):
    store, _ = finished
    replies = [bad for bad, _ in _BAD_REPLIES.values()][: config.max_repair_retries + 1]
    llm = FakeLLM({"judge": replies})
    verdict, outcome = run_judge(store, source, "n1/ch01", llm, config)
    assert verdict is None
    assert outcome.exhausted
    assert len(outcome.attempts) == config.max_repair_retries + 1


def test_deduction_without_evidence_is_retried(finished, source, config):
    """扣分（低于 5 分）不给证据，作者校准时没法判断，算不合格；满分可以不给。"""
    store, _ = finished
    metrics = EXPECTED_METRICS["n1"]
    bare = json.loads(_verdict(metrics, score=3))
    for item in bare["scores"]:
        item["evidence"] = []
    full = json.loads(_verdict(metrics, score=5))
    for item in full["scores"]:
        item["evidence"] = []
    llm = FakeLLM(
        {"judge": [json.dumps(bare, ensure_ascii=False), json.dumps(full, ensure_ascii=False)]}
    )
    verdict, outcome = run_judge(store, source, "n1/ch01", llm, config)
    assert verdict is not None and len(outcome.attempts) == 2
    feedback = llm.calls[1][1][-1]["content"]
    assert "证据" in feedback and metrics[0] in feedback


def test_run_judge_uses_given_node(finished, source, config):
    store, _ = finished
    llm = FakeLLM({"judge_cross": [_verdict(EXPECTED_METRICS["n4"])]})
    verdict, _ = run_judge(store, source, "n4/E01", llm, config, node="judge_cross")
    assert verdict is not None
    assert [node for node, _ in llm.calls] == ["judge_cross"]


def test_judge_prompt_is_instructions_plus_rubric_and_materials(finished, source, config):
    store, _ = finished
    llm = FakeLLM({"judge": [_verdict(EXPECTED_METRICS["n5"])]})
    run_judge(store, source, "n5/E01", llm, config)
    system, user = (m["content"] for m in llm.calls[0][1])
    assert load_rubric("n5").text in system
    assert "JSON" in system.split("## one_beat")[0]  # 评委说明在评分卡之前
    assert json.loads(user) == judge_materials(store, source, "n5/E01")


# ---- 评审材料 ----


def test_judge_materials_for_n4_include_source_and_script(finished, source):
    store, _ = finished
    materials = judge_materials(store, source, "n4/E01")
    texts = [p["source_text"] for p in materials["plot_points"]]
    # 原文按段落号取，行首带段落号，评委才能在证据里指出是哪一段
    assert any("[1] 雨从傍晚下到深夜" in t for t in texts)
    lines = [line for scene in materials["script"] for line in scene["lines"]]
    assert {"type": "inner", "speaker": "林晚", "text": "这个字迹，三年前就该断了联系的。"} in [
        {k: line[k] for k in ("type", "speaker", "text")} for line in lines
    ]
    assert materials["episode"]["hook"]


def test_judge_materials_for_n5_cover_every_shot_source(finished, source):
    store, _ = finished
    materials = judge_materials(store, source, "n5/E01")
    shots = [shot for scene in materials["storyboard"] for shot in scene["shots"]]
    assert shots and all(shot["keyframe"] for shot in shots)
    quoted = "\n".join(materials["source_paragraphs"].values())
    for shot in shots:
        chapter, start, end = shot["source_ref"]["chapter"], *shot["source_ref"]["paragraphs"]
        for index in range(start, end + 1):
            text = source.chapter(chapter).paragraphs[index - 1].text
            assert f"[{index}] {text}" in quoted
    assert materials["script"]


@pytest.mark.parametrize(
    ("key", "fields"),
    [
        ("n1/ch02", {"chapter_text", "understanding"}),
        ("n2/bible_draft", {"mentions", "bible_draft"}),
        ("n3/plan_draft", {"plot_points", "plan"}),
    ],
)
def test_judge_materials_for_upstream_nodes(finished, source, key, fields):
    store, _ = finished
    materials = judge_materials(store, source, key)
    assert set(materials) == fields
    assert all(materials[f] for f in fields)


def test_judge_materials_reject_unknown_key(finished, source):
    store, _ = finished
    with pytest.raises(ValueError, match="评委"):
        judge_materials(store, source, "review1/plan")


@pytest.mark.parametrize(
    "wrap",
    [
        lambda scores: json.dumps(scores, ensure_ascii=False),  # 只给了评分列表
        lambda scores: json.dumps([{"scores": scores}], ensure_ascii=False),  # 用方括号包了一层
    ],
)
def test_bare_or_wrapped_score_list_is_accepted(finished, source, config, wrap):
    """千问常省掉外层 {"scores": ...}，或用数组包一层（devlog #50）：程序兜底，不让它白白重试。"""
    store, _ = finished
    scores = json.loads(_verdict(EXPECTED_METRICS["n1"]))["scores"]
    llm = FakeLLM({"judge_cross": [wrap(scores)]})
    verdict, outcome = run_judge(store, source, "n1/ch01", llm, config, node="judge_cross")
    assert verdict is not None and len(outcome.attempts) == 1


def test_list_of_non_scores_is_still_rejected(finished, source, config):
    store, _ = finished
    attempts = config.max_repair_retries + 1
    llm = FakeLLM({"judge": ["[1, 2, 3]"] * attempts})
    verdict, outcome = run_judge(store, source, "n1/ch01", llm, config)
    assert verdict is None and outcome.exhausted
