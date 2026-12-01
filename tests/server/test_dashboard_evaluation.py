"""数据看板读取独立评测快照；所有文件均为临时夹具。"""

import json
import os
from pathlib import Path

import pytest

SNAPSHOT_NAME = "dashboard-summary.json"
SOURCE_HASH = "a" * 64
DATASET_HASH = "b" * 64
RUBRIC_HASH = "c" * 64
GROUP_ONLY = (
    "评委模型与评测集、评分卡指纹缺失时标为未知。分数只在本组内有效，不能与其他组比较或合并。"
)
EXCLUDED_SCORE_REASON = "已排除状态非正常或本维度缺少有效整数评分的样本"


def document() -> dict:
    return {
        "schemaVersion": 1,
        "sources": [{"sha256": SOURCE_HASH, "size_bytes": 150}],
        "groups": [
            {
                "identity": {
                    "dataset_name": "测试评测集",
                    "dataset_version": "v1",
                    "dataset_fingerprint": DATASET_HASH,
                    "node": "n1",
                    "rubric_version": 2,
                    "rubric_fingerprint": RUBRIC_HASH,
                    "experiment": "fixed",
                    "config_version": "v2",
                    "repeat": 1,
                    "judge_model": "test-judge",
                    "data_date": "2026-11-28",
                    "annotation_source": "ai_assisted",
                },
                "sample_count": 4,
                "unknown_reasons": {},
                "rubric_version_label": "第 2 版",
                "limitations": [
                    "历史评测数据，不代表当前作品的质量评分。",
                    "AI 助手代标注，非作者本人评分。",
                    "历史校准为小样本，一致率仅作参考。",
                ],
                "source_sha256s": [SOURCE_HASH],
                "program": {
                    "paragraph_coverage": {
                        "state": "ok",
                        "numerator": 5,
                        "denominator": 9,
                        "excluded_count": 0,
                        "reason": None,
                    },
                },
                "judge": {},
                "exact": {},
                "within_one": {},
            },
        ],
    }


def read(root: Path | None):
    from novel2storyboard.server.dashboard_evaluation import DashboardEvaluationService

    return DashboardEvaluationService(root).read()


@pytest.fixture
def root(tmp_path):
    return tmp_path.resolve()


def write(root, payload):
    snapshot = root / SNAPSHOT_NAME
    snapshot.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return snapshot


def test_dashboard_evaluation_reads_fixed_snapshot_without_writing(root):
    snapshot = write(root, document())
    before = snapshot.stat()
    result = read(root)
    assert result.state == "ok"
    assert result.reason is None
    group = result.snapshot.groups[0]
    assert group.identity.rubric_fingerprint == RUBRIC_HASH
    assert group.source_sha256s == [SOURCE_HASH]
    assert group.program["paragraph_coverage"].numerator == 5
    assert group.program["paragraph_coverage"].denominator == 9
    assert group.limitations[1] == "AI 助手代标注，非作者本人评分。"
    assert snapshot.stat().st_mtime_ns == before.st_mtime_ns
    assert list(root.iterdir()) == [snapshot]


def test_dashboard_evaluation_missing_root_creates_nothing(root):
    missing = root / "未创建"
    result = read(missing)
    assert result.state == "unavailable"
    assert result.snapshot is None
    assert not missing.exists()
    assert read(None).state == "unavailable"
    assert read(Path("相对路径")).state == "unavailable"


@pytest.mark.parametrize(
    "variant", ["frozen", "rubric_v2", "rubric_v2_repeat", "n3_v4", "n3_v5", "pipeline", "baseline"]
)
def test_dashboard_evaluation_reads_fixed_group_labels(root, variant):
    payload = document()
    original = payload["groups"][0]
    original["limitations"].append(GROUP_ONLY)
    payload["groups"] = [
        {**original, "variant": variant, "judge_node": slot} for slot in ("judge", "judge_cross")
    ]
    write(root, payload)
    result = read(root)
    assert result.state == "ok"
    assert [(g.variant, g.judge_node) for g in result.snapshot.groups] == [
        (variant, "judge"),
        (variant, "judge_cross"),
    ]


@pytest.mark.parametrize("kind", ["label_agreement", "judge_repeat"])
def test_calibration_requires_its_limitations_with_unknown_annotation_identity(root, kind):
    payload = document()
    group = payload["groups"][0]
    group["calibration_kind"] = kind
    group["identity"]["annotation_source"] = None
    group["unknown_reasons"] = {"annotation_source": "缺少校准标注来源"}
    if kind == "judge_repeat":
        group["limitations"][1] = "评委重复评分用于核对评委自身的一致性。"
    write(root, payload)
    assert read(root).state == "ok"
    del group["limitations"][1]
    write(root, payload)
    assert read(root).state == "unavailable"


def test_judge_repeat_rejects_published_annotation_agreement(root):
    payload = document()
    group = payload["groups"][0]
    group["calibration_kind"] = "judge_repeat"
    group["limitations"].insert(-1, "评委重复评分用于核对评委自身的一致性。")
    write(root, payload)
    assert read(root).state == "ok"
    metric = {"state": "ok", "numerator": 1, "denominator": 1}
    group["judge"] = group["exact"] = group["within_one"] = {"accuracy": metric}
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"\xff",
        b'{"schemaVersion":2,"sources":[],"groups":[]}',
        b'{"schemaVersion":true,"sources":[],"groups":[]}',
        b'{"schemaVersion":1,"schemaVersion":1,"sources":[],"groups":[]}',
        b"\0" * (1024 * 1024 + 1),
    ],
)
def test_dashboard_evaluation_invalid_snapshot_returns_only_unavailable(root, raw):
    snapshot = root / SNAPSHOT_NAME
    snapshot.write_bytes(raw)
    result = read(root)
    assert result.state == "unavailable"
    assert result.snapshot is None
    assert result.reason
    assert str(root) not in result.reason
    assert snapshot.read_bytes() == raw


@pytest.mark.parametrize(
    "change",
    [
        {"source_sha256s": ["d" * 64]},
        {"source_sha256s": [SOURCE_HASH, SOURCE_HASH]},
        {"rubric_version_label": "第 3 版"},
        {"unknown_reasons": {"repeat": "随意内容"}},
        {"limitations": ["故事正文"]},
        {"limitations": ["历史评测数据，不代表当前作品的质量评分。"]},
        {"judge_notes": {"accuracy": "评分理由原文"}},
        {"program": {"author_edits": {}}},
        {"sample_count": True},
        {"sample_count": None},
        {"calibration_kind": "随意原文"},
        {"variant": "随意原文"},
        {"judge_node": "随意原文"},
    ],
)
def test_dashboard_evaluation_rejects_unverifiable_or_extra_group_fields(root, change):
    payload = document()
    payload["groups"][0].update(change)
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("judge_model", "sk-fake-test-value"),
        ("dataset_name", "/私人资料"),
        ("config_version", "../私有台账"),
        ("data_date", "2026-02-29"),
        ("rubric_fingerprint", "invalid"),
        ("repeat", 0),
        ("annotation_source", "这是正文"),
    ],
)
def test_dashboard_evaluation_rejects_invalid_metadata_values(root, field, value):
    payload = document()
    payload["groups"][0]["identity"][field] = value
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_evaluation_requires_explicit_unknown_fields_and_sources(root):
    payload = document()
    del payload["groups"][0]["identity"]["data_date"]
    write(root, payload)
    assert read(root).state == "unavailable"
    payload = document()
    payload["sources"][0]["path"] = "/私人资料"
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_evaluation_keeps_nulls_and_explains_them(root):
    from novel2storyboard.server.dashboard_evaluation import (
        EvaluationGroup,
        EvaluationIdentity,
        EvaluationSnapshot,
        SnapshotSource,
    )

    snapshot = EvaluationSnapshot(
        schemaVersion=1,
        sources=[SnapshotSource(sha256=SOURCE_HASH, size_bytes=150)],
        groups=[
            EvaluationGroup(
                identity=EvaluationIdentity(dataset_name="历史评测集"),
                sample_count=None,
                source_sha256s=[SOURCE_HASH],
                program={},
                judge={},
                exact={},
                within_one={},
            ),
        ],
    )
    write(root, snapshot.model_dump())
    result = read(root)
    assert result.state == "ok"
    group = result.snapshot.groups[0]
    assert group.identity.rubric_version is None
    assert group.rubric_version_label == "未知版本"
    assert group.unknown_reasons["rubric_version"]
    assert group.unknown_reasons["sample_count"]
    assert "dataset_name" not in group.unknown_reasons


@pytest.mark.parametrize("field", ["program", "judge", "exact"])
def test_dashboard_evaluation_rejects_inconsistent_denominators(root, field):
    payload = document()
    group = payload["groups"][0]
    group[field] = {
        "paragraph_coverage" if field == "program" else "accuracy": {
            "state": "ok",
            "numerator": 5,
            "denominator": 0,
            "excluded_count": 0,
            "reason": None,
        },
    }
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_evaluation_agreement_requires_same_denominator(root):
    payload = document()
    group = payload["groups"][0]
    pair = {"state": "ok", "numerator": 1, "denominator": 2, "excluded_count": 0, "reason": None}
    group["exact"] = {"accuracy": pair}
    group["within_one"] = {"accuracy": dict(pair, denominator=3)}
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize("problem", ["小数分子", "评分超组", "配对超评分"])
def test_dashboard_evaluation_rejects_impossible_counts(root, problem):
    payload = document()
    group = payload["groups"][0]
    metric = {"state": "ok", "numerator": 2, "denominator": 2, "excluded_count": 0, "reason": None}
    group["variant"] = "frozen"
    group["limitations"].append(GROUP_ONLY)
    if problem == "小数分子":
        group["program"]["paragraph_coverage"]["numerator"] = 1.5
    elif problem == "评分超组":
        group["judge"] = {"accuracy": dict(metric, numerator=5, denominator=5)}
    else:
        group["judge"] = {"accuracy": dict(metric, numerator=5, denominator=1)}
        group["exact"] = group["within_one"] = {"accuracy": metric}
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize("link", ["文件", "父目录", "硬链接", "管道"])
def test_dashboard_evaluation_does_not_follow_links_or_read_special_files(root, link):
    actual = root / "真实目录"
    actual.mkdir()
    outside = write(actual, document())
    target = root / SNAPSHOT_NAME
    read_root = root
    if link == "文件":
        target.symlink_to(outside)
    elif link == "父目录":
        read_root = root / "父目录链接"
        read_root.symlink_to(actual, target_is_directory=True)
    elif link == "硬链接":
        os.link(outside, target)
    else:
        os.mkfifo(target)
    result = read(read_root)
    assert result.state == "unavailable"
    assert result.snapshot is None
    assert json.loads(outside.read_bytes()) == document()


def test_dashboard_evaluation_keeps_only_verifiable_partial_coverage(root):
    payload = document()
    coverage = payload["groups"][0]["program"]["paragraph_coverage"]
    coverage.update(state="partial", excluded_count=1, reason="缺少可核验的原始分子或分母")
    write(root, payload)
    result = read(root)
    assert result.state == "ok"
    assert result.snapshot.groups[0].program["paragraph_coverage"].excluded_count == 1
    coverage["excluded_count"] = 0
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_evaluation_requires_explicit_explanations(root):
    payload = document()
    del payload["groups"][0]["unknown_reasons"]
    write(root, payload)
    assert read(root).state == "unavailable"


def judge_metric(state="ok", numerator=19, denominator=4, excluded_count=0, reason=None):
    return {
        "state": state,
        "numerator": numerator,
        "denominator": denominator,
        "excluded_count": excluded_count,
        "reason": reason,
    }


def judge_group(payload, metric):
    group = payload["groups"][0]
    group["variant"] = "frozen"
    group["limitations"].append(GROUP_ONLY)
    group["judge"]["accuracy"] = metric
    return group


def omit_identity(group, **unknown):
    for field in unknown:
        group["identity"][field] = None
    group["unknown_reasons"].update(unknown)


def test_dashboard_judge_keeps_missing_fingerprints_and_model_unknown(root):
    payload = document()
    group = judge_group(payload, judge_metric())
    omit_identity(
        group,
        dataset_fingerprint="缺少历史评测集冻结指纹",
        rubric_fingerprint="缺少历史评分卡内容指纹",
        judge_model="缺少历史评委模型",
        config_version="缺少历史配置版本",
    )
    write(root, payload)
    result = read(root)
    assert result.state == "ok"
    score = result.snapshot.groups[0]
    assert score.judge["accuracy"].numerator == 19
    assert score.judge["accuracy"].denominator == 4
    assert score.identity.judge_model is None
    assert score.identity.dataset_fingerprint is None
    assert score.identity.rubric_fingerprint is None
    assert GROUP_ONLY in score.limitations
    group["limitations"].remove(GROUP_ONLY)
    write(root, payload)
    assert read(root).state == "unavailable"
    group["limitations"].append("允许跨组比较或合并。")
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize(
    "field", ["dataset_name", "node", "rubric_version", "experiment", "repeat", "variant"]
)
def test_can_display_judge_requires_each_of_the_six_group_fields(field):
    from novel2storyboard.server.dashboard_evaluation import EvaluationIdentity, can_display_judge

    identity = {
        "dataset_name": "假评测集",
        "node": "n1",
        "rubric_version": 1,
        "experiment": "demo",
        "repeat": 1,
    }
    assert can_display_judge(EvaluationIdentity(**identity), "frozen")
    if field == "variant":
        assert not can_display_judge(EvaluationIdentity(**identity), None)
    else:
        identity[field] = None
        assert not can_display_judge(EvaluationIdentity(**identity), "frozen")


def test_dashboard_judge_rejects_a_published_mean_without_variant(root):
    payload = document()
    payload["groups"][0]["judge"]["accuracy"] = judge_metric()
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize("sample_count", [0, 4])
def test_dashboard_judge_rejects_unknown_if_scoring_inputs_are_known(root, sample_count):
    payload = document()
    group = judge_group(
        payload, judge_metric("unknown", None, None, None, "缺少可核验的原始分子或分母")
    )
    group["sample_count"] = sample_count
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_judge_keeps_unknown_when_samples_are_missing(root):
    payload = document()
    group = judge_group(
        payload, judge_metric("unknown", None, None, None, "缺少可核验的原始分子或分母")
    )
    group["sample_count"] = None
    group["unknown_reasons"]["sample_count"] = "缺少可核验的样本数"
    write(root, payload)
    assert read(root).state == "ok"


@pytest.mark.parametrize(
    ("sample_count", "metric"),
    [
        (4, judge_metric("partial", 13, 3, 1, EXCLUDED_SCORE_REASON)),
        (4, judge_metric("partial", 0, 0, 4, EXCLUDED_SCORE_REASON)),
        (0, judge_metric("empty", 0, 0, 0, "没有有效样本")),
    ],
)
def test_dashboard_judge_accepts_partial_all_excluded_and_empty_sources(root, sample_count, metric):
    payload = document()
    group = judge_group(payload, metric)
    group["sample_count"] = sample_count
    write(root, payload)
    result = read(root)
    assert result.state == "ok"
    assert result.snapshot.groups[0].judge["accuracy"].model_dump() == metric


@pytest.mark.parametrize(
    "metric",
    [
        judge_metric("ok", 11, 3, 1),
        judge_metric("ok", 11, 3, 0),
        judge_metric("ok", 11, 3, None),
        judge_metric("partial", 13, 3, 0, EXCLUDED_SCORE_REASON),
        judge_metric("partial", 13, 3, 2, EXCLUDED_SCORE_REASON),
        judge_metric("partial", 13, 3, 1, "缺少可核验的原始分子或分母"),
        judge_metric("partial", 1, 0, 4, EXCLUDED_SCORE_REASON),
        judge_metric("empty", 0, 0, 4, "没有有效样本"),
        judge_metric("unrecorded", 0, 0, 4, "没有可比较的有效配对"),
    ],
)
def test_dashboard_judge_rejects_inconsistent_scoring_coverage(root, metric):
    payload = document()
    judge_group(payload, metric)
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize("section", ["program", "exact"])
def test_dashboard_judge_exclusion_reason_is_not_allowed_for_other_kinds(root, section):
    payload = document()
    group = judge_group(payload, judge_metric())
    score_only = judge_metric("partial", 2, 3, 1, EXCLUDED_SCORE_REASON)
    if section == "program":
        group["program"]["paragraph_coverage"] = score_only
    else:
        group["exact"]["accuracy"] = group["within_one"]["accuracy"] = score_only
    write(root, payload)
    assert read(root).state == "unavailable"


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("rubric_fingerprint", "缺少历史评分卡内容指纹"),
        ("annotation_source", "缺少校准标注来源"),
    ],
)
def test_dashboard_agreement_still_requires_separate_complete_identity(root, field, reason):
    payload = document()
    group = judge_group(payload, judge_metric())
    omit_identity(group, **{field: reason})
    if field == "annotation_source":
        group["limitations"] = [group["limitations"][0], GROUP_ONLY]
    # 完整配对身份缺失时，连“没有配对”的 0／0 也不能公开作结论。
    pair = judge_metric("unrecorded", 0, 0, 0, "没有可比较的有效配对")
    group["exact"]["accuracy"] = group["within_one"]["accuracy"] = pair
    write(root, payload)
    assert read(root).state == "unavailable"


def test_dashboard_agreement_with_full_pair_identity_can_lack_group_mean_variant(root):
    payload = document()
    group = payload["groups"][0]
    group["judge"]["accuracy"] = judge_metric(
        "unknown", None, None, None, "缺少可核验的历史版本或评委身份"
    )
    group["exact"]["accuracy"] = judge_metric("ok", 2, 4)
    group["within_one"]["accuracy"] = judge_metric("ok", 3, 4)
    write(root, payload)
    result = read(root)
    assert result.state == "ok"
    assert result.snapshot.groups[0].judge["accuracy"].state == "unknown"
    assert result.snapshot.groups[0].exact["accuracy"].denominator == 4
    group["exact"]["accuracy"]["denominator"] = group["within_one"]["accuracy"]["denominator"] = 5
    write(root, payload)
    assert read(root).state == "unavailable"
