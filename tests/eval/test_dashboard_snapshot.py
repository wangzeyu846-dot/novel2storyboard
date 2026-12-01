import hashlib
import json
import subprocess
from copy import deepcopy

import pytest

from novel2storyboard.eval import dashboard_snapshot as snapshot


def _group(*, variant="frozen", **identity):
    identity = {
        "dataset_name": "fixture",
        "dataset_version": "v1",
        "dataset_fingerprint": "a" * 64,
        "node": "n5",
        "rubric_version": 2,
        "rubric_fingerprint": "b" * 64,
        "experiment": "frozen",
        "config_version": "v2",
        "repeat": 1,
        "judge_model": "judge-fixture",
        "data_date": "2026-11-01",
        "annotation_source": "ai_assisted",
        **identity,
    }
    return {
        "variant": variant,
        "source_ids": ["fixture"],
        "identity": identity,
        "annotation_identity": identity.copy(),
        "samples": [
            {"sample_id": "A", "status": "ok", "scores": {"faithful": 5, "drawable": 4}},
            {"sample_id": "B", "status": "ok", "scores": {"faithful": 3, "drawable": 2}},
        ],
        "annotations": [
            {"sample_id": "A", "scores": {"faithful": 5, "one_beat": 4}},
            {"sample_id": "B", "scores": {"faithful": 2, "drawable": 5}},
            {"sample_id": "C", "scores": {"faithful": 3}},
        ],
    }


def _convert(*groups):
    return snapshot.convert_snapshot(groups, {"fixture": b"fake approved evidence"})


def _counts(metric):
    return metric.state, metric.numerator, metric.denominator


def test_pairs_only_share_sample_and_dimension_and_use_same_denominator():
    group = _convert(_group()).groups[0]
    assert _counts(group.judge["faithful"]) == ("ok", 8, 2)
    assert _counts(group.exact["faithful"]) == ("ok", 1, 2)
    assert _counts(group.within_one["faithful"]) == ("ok", 2, 2)
    assert _counts(group.within_one["drawable"]) == ("ok", 0, 1)
    assert _counts(group.exact["one_beat"]) == ("unrecorded", 0, 0)
    assert any("AI 助手代标注" in item for item in group.limitations)
    assert any("小样本" in item for item in group.limitations)


def test_label_agreement_keeps_historical_limits_without_inventing_annotation_identity():
    evidence = _group(annotation_source=None)
    old, calibration = _convert(
        evidence, {**evidence, "calibration_kind": "label_agreement"}
    ).groups
    assert "calibration_kind" not in old.model_dump()
    assert not any("AI 助手" in item for item in old.limitations)
    assert calibration.identity.annotation_source is None
    assert any("AI 助手代标注，非作者本人评分" in item for item in calibration.limitations)
    assert any("小样本" in item for item in calibration.limitations)
    assert _counts(calibration.exact["faithful"]) == ("unknown", None, None)


def test_repeat_scores_never_enter_annotation_agreement():
    group = _convert({**_group(), "calibration_kind": "judge_repeat"}).groups[0]
    assert _counts(group.judge["faithful"]) == ("ok", 8, 2)
    for table in (group.exact, group.within_one):
        assert _counts(table["faithful"]) == ("unknown", None, None)
    assert any("评委重复评分" in item for item in group.limitations)


def test_calibration_kind_accepts_only_fixed_categories():
    with pytest.raises(ValueError):
        _convert({**_group(), "calibration_kind": "任意原文"})


def test_historical_ai_label_agreement_rejects_contradictory_author_identity():
    with pytest.raises(ValueError):
        _convert({**_group(annotation_source="author"), "calibration_kind": "label_agreement"})


@pytest.mark.parametrize(
    "change",
    [{"dataset_fingerprint": "c" * 64}, {"rubric_version": 3}, {"repeat": 2}],
)
def test_same_name_separates_dataset_rubric_and_repeat(change):
    second = _group(**change)
    second["samples"][0]["scores"]["faithful"] = 1
    groups = _convert(_group(), second).groups
    assert [group.judge["faithful"].numerator for group in groups] == [8, 4]


def test_group_labels_distinguish_variants_and_slots_without_filling_identity():
    evidence = _group(variant=None, config_version=None, judge_model=None)
    labels = [
        {"variant": "pipeline", "judge_node": "judge"},
        {"variant": "baseline", "judge_node": "judge"},
        {"variant": "pipeline", "judge_node": "judge_cross"},
    ]
    separate = [{**deepcopy(evidence), **label} for label in labels]
    for i, rows in enumerate(separate):
        rows["samples"][0]["scores"]["faithful"] = i + 1
    result = _convert(evidence, *separate).model_dump()
    old, *groups = result["groups"]
    assert "variant" not in old and "judge_node" not in old
    for group, label, total in zip(groups, labels, (4, 5, 6), strict=True):
        assert {key: group.get(key) for key in label} == label
        assert group["identity"] == old["identity"]
        assert group["identity"]["config_version"] is group["identity"]["judge_model"] is None
        assert group["judge"]["faithful"]["numerator"] == total


@pytest.mark.parametrize("field", ["variant", "judge_node"])
def test_converter_rejects_free_text_group_labels(field):
    with pytest.raises(ValueError):
        _convert({**_group(), field: "任意标识"})


def test_missing_versions_stay_null_and_do_not_borrow_source_hash():
    output = _convert(_group(dataset_fingerprint=None, rubric_version=None, data_date=None))
    group = output.groups[0]
    assert group.identity.dataset_fingerprint is None
    assert group.identity.rubric_version is None
    assert group.rubric_version_label == "未知版本"
    assert set(group.unknown_reasons) >= {"dataset_fingerprint", "rubric_version", "data_date"}
    assert _counts(group.exact["faithful"]) == ("unknown", None, None)
    assert output.sources[0].sha256 == hashlib.sha256(b"fake approved evidence").hexdigest()
    assert group.source_sha256s == [output.sources[0].sha256]


@pytest.mark.parametrize("change", [None, {"rubric_version": 1}, {"repeat": 2}])
def test_agreement_requires_independently_matching_annotation_identity(change):
    evidence = _group()
    if change is None:
        del evidence["annotation_identity"]
    else:
        evidence["annotation_identity"].update(change)
    group = _convert(evidence).groups[0]
    assert _counts(group.judge["faithful"]) == ("ok", 8, 2)
    assert _counts(group.exact["faithful"]) == ("unknown", None, None)


def test_failed_degraded_and_invalid_scores_are_excluded_and_counted():
    evidence = _group()
    evidence["samples"][0]["status"] = "degraded"
    evidence["samples"].append(
        {"sample_id": "failed", "status": "judge_failed", "scores": {"faithful": 5}}
    )
    evidence["samples"].extend(
        {"sample_id": f"invalid-{index}", "status": "ok", "scores": {"faithful": score}}
        for index, score in enumerate((0, 6, True, 3.0, "5"))
    )
    group = _convert(evidence).groups[0]
    assert _counts(group.judge["faithful"]) == ("partial", 3, 1)
    assert group.judge["faithful"].excluded_count == 7
    assert _counts(group.exact["faithful"]) == ("ok", 0, 1)


def test_judge_means_use_group_evidence_independently_of_annotation_identity():
    evidence = _group(
        dataset_fingerprint=None,
        rubric_fingerprint=None,
        config_version=None,
        judge_model=None,
        dataset_version=None,
        data_date=None,
        annotation_source=None,
    )
    group = _convert(evidence).groups[0]
    assert _counts(group.judge["faithful"]) == ("ok", 8, 2)
    assert group.judge["faithful"].excluded_count == 0
    for table in (group.exact, group.within_one):
        assert _counts(table["faithful"]) == ("unknown", None, None)


@pytest.mark.parametrize(
    "field", ["variant", "dataset_name", "experiment", "repeat", "rubric_version"]
)
def test_judge_requires_each_grouping_field(field):
    group = _convert(_group(**{field: None})).groups[0]
    assert _counts(group.judge["faithful"]) == ("unknown", None, None)
    if field == "variant":
        assert _counts(group.exact["faithful"]) == ("ok", 1, 2)


def test_judge_excludes_all_invalid_scores_for_one_dimension_only():
    evidence = _group()
    evidence["samples"][1]["scores"].pop("drawable")
    group = _convert(evidence).groups[0]
    assert _counts(group.judge["faithful"]) == ("ok", 8, 2)
    assert _counts(group.judge["drawable"]) == ("partial", 4, 1)
    assert group.judge["drawable"].excluded_count == 1
    assert _counts(group.judge["one_beat"]) == ("partial", 0, 0)
    assert group.judge["one_beat"].excluded_count == 2


@pytest.mark.parametrize("per_row", [None, 3, 2.0, "2", True])
def test_explicit_sample_rubric_version_must_match_group_and_type(per_row):
    evidence = _group()
    evidence["samples"][0]["rubric_version"] = 2
    evidence["samples"][1]["rubric_version"] = per_row
    with pytest.raises(ValueError):
        _convert(evidence)


def test_explicit_sample_version_cannot_supply_missing_group_version():
    evidence = _group(rubric_version=None)
    evidence["samples"][0]["rubric_version"] = 2
    with pytest.raises(ValueError):
        _convert(evidence)


@pytest.mark.parametrize(
    ("field", "conflict"),
    [
        ("dataset_name", "其他集合"),
        ("node", "n4"),
        ("experiment", "其他实验"),
        ("variant", "baseline"),
        ("judge_node", "judge_cross"),
        ("repeat", True),
        ("dataset_fingerprint", "d" * 64),
        ("rubric_fingerprint", "d" * 64),
    ],
)
def test_explicit_sample_group_labels_must_match_the_group(field, conflict):
    evidence = {**_group(), "judge_node": "judge"}
    row = evidence["samples"][0]
    row[field] = evidence.get(field, evidence["identity"].get(field))
    assert _counts(_convert(evidence).groups[0].judge["faithful"]) == ("ok", 8, 2)
    row[field] = conflict
    with pytest.raises(ValueError):
        _convert(evidence)


def test_duplicate_sample_is_rejected_instead_of_overwriting_scores():
    evidence = _group()
    evidence["annotations"].append(deepcopy(evidence["annotations"][0]))
    with pytest.raises(ValueError):
        _convert(evidence)


def test_program_uses_exact_counts_and_summary_only_with_complete_evidence():
    evidence = _group()
    evidence["samples"][0].update(
        program={"duration_in_target": {"numerator": 1, "denominator": 1}},
        summary={"attempt_count": 1, "first_pass": True},
    )
    evidence["samples"][1].update(
        program={"duration_in_target": {"numerator": 0, "denominator": 2}},
        call_count=3,
    )
    group = _convert(evidence).groups[0]
    assert _counts(group.program["duration_in_target"]) == ("ok", 1, 3)
    assert _counts(group.program["generation_retry_rate"]) == ("unknown", None, None)
    assert _counts(group.program["generation_first_pass_rate"]) == ("unknown", None, None)
    evidence["samples"][1]["summary"] = {"attempt_count": 3, "first_pass": False}
    group = _convert(evidence).groups[0]
    assert _counts(group.program["generation_retry_rate"]) == ("ok", 1, 2)
    assert _counts(group.program["generation_first_pass_rate"]) == ("ok", 1, 2)


def test_verified_zero_requests_do_not_enter_generation_denominator():
    evidence = _group()
    evidence["samples"][0]["summary"] = {"attempt_count": 0, "first_pass": False}
    evidence["samples"][1]["summary"] = {"attempt_count": 1, "first_pass": True}
    group = _convert(evidence).groups[0]
    assert _counts(group.program["generation_retry_rate"]) == ("ok", 0, 1)
    assert _counts(group.program["generation_first_pass_rate"]) == ("ok", 1, 1)


def test_rounded_percent_and_sensitive_fields_never_become_evidence_or_output():
    evidence = _group()
    evidence["samples"][0].update(
        program={"duration_in_target": {"display_percent": "83%"}},
        reason="私有评分理由",
        passage="隔离的原文片段",
        api_key="sk-fixture-secret",
        expected_edits=9,
    )
    result = _convert(evidence)
    assert _counts(result.groups[0].program["duration_in_target"]) == ("unknown", None, None)
    dump = result.model_dump_json(by_alias=True)
    for excluded in (
        "83%",
        "私有评分理由",
        "隔离的原文片段",
        "sk-fixture-secret",
        "expected_edits",
    ):
        assert excluded not in dump


def test_missing_samples_are_unknown_and_known_empty_has_zero_denominator():
    unknown = _group()
    unknown["samples"] = None
    empty = _group()
    empty["samples"] = []
    first, second = _convert(unknown, empty).groups
    assert first.sample_count is None
    assert _counts(first.judge["faithful"]) == ("unknown", None, None)
    assert _counts(first.program["duration_in_target"]) == ("unknown", None, None)
    assert second.sample_count == 0
    assert _counts(second.judge["faithful"]) == ("empty", 0, 0)
    assert _counts(second.program["duration_in_target"]) == ("empty", 0, 0)


def test_group_must_reference_a_provided_source():
    evidence = _group()
    evidence["source_ids"] = ["missing"]
    with pytest.raises(ValueError):
        _convert(evidence)


def test_frozen_n5_uses_pristine_board_counts_and_keeps_unknown_summary():
    sources = {
        "sample-list": b'[[samples]]\nkey = "n5/E01"\n[[samples]]\nkey = "n5/E02"\n',
        "statistics": b'{"n5/E01":{"padded_shots":2,"calls":{"attempts":1,"exhausted":false}},'
        b'"n5/E02":{"padded_shots":null}}',
        "first-board": b'{"episode":{"episode_id":"E01", "scenes":[{"shots":[{}, {}, {}]}]}}',
        "second-board": b'{"episode":{"episode_id":"E02", "scenes":[{"shots":[{}, {}]}]}}',
    }
    group = snapshot.convert_snapshot(
        [],
        sources,
        frozen_n5=[
            {
                "dataset_name": "fixture",
                "samples_id": "sample-list",
                "generation_stats_id": "statistics",
                "storyboard_ids": {"n5/E01": "first-board", "n5/E02": "second-board"},
            }
        ],
    ).groups[0]
    assert group.sample_count == 2
    assert _counts(group.program["padded_shot_ratio"]) == ("partial", 2, 3)
    assert group.program["padded_shot_ratio"].excluded_count == 1
    assert _counts(group.program["generation_first_pass_rate"]) == ("unknown", None, None)
    assert _counts(group.program["duration_in_target"]) == ("unknown", None, None)
    assert group.identity.dataset_fingerprint is None


def test_frozen_n5_rejects_nonarray_shots_instead_of_counting_text():
    sources = {
        "sample-list": b'[[samples]]\nkey = "n5/E01"\n',
        "statistics": b'{"n5/E01":{"padded_shots":2}}',
        "board": b'{"episode":{"episode_id":"E01", "scenes":[{"shots":"text"}]}}',
    }
    with pytest.raises(ValueError):
        snapshot.convert_snapshot(
            [],
            sources,
            frozen_n5=[
                {
                    "dataset_name": "fixture",
                    "samples_id": "sample-list",
                    "generation_stats_id": "statistics",
                    "storyboard_ids": {"n5/E01": "board"},
                }
            ],
        )


@pytest.fixture
def git_repository(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    return git


def test_command_checks_fixed_bytes_and_only_writes_stdout(tmp_path, capsys, git_repository):
    git = git_repository
    source = tmp_path / "source.dat"
    raw = b"fake approved evidence"
    source.write_bytes(raw)
    groups = tmp_path / "evidence.json"
    normalized = json.dumps([_group()]).encode()
    groups.write_bytes(normalized)
    git("add", source.name, groups.name)
    git("commit", "-qm", "第一份假证据")
    manifest = tmp_path / "input.json"
    manifest.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "id": "fixture",
                        "path": source.name,
                        "size_bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    },
                    {
                        "id": "normalized",
                        "path": groups.name,
                        "size_bytes": len(normalized),
                        "sha256": hashlib.sha256(normalized).hexdigest(),
                    },
                ],
                "group_ids": ["normalized"],
            }
        ),
        encoding="utf-8",
    )
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["schemaVersion"] == 1
    assert {item["sha256"] for item in result["sources"]} == {
        hashlib.sha256(raw).hexdigest(),
        hashlib.sha256(normalized).hexdigest(),
    }
    assert result["groups"][0]["judge"]["faithful"]["numerator"] == 8
    assert len(result["groups"][0]["source_sha256s"]) == 2
    assert source.name not in json.dumps(result)
    original = manifest.read_text()
    manifest.write_text(json.dumps({**json.loads(original), "groups": [_group()]}))
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) != 0
    assert capsys.readouterr().out == ""
    manifest.write_text(original)
    source.write_bytes(b"x" * len(raw))
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) == 0
    capsys.readouterr()
    git("add", source.name)
    git("commit", "-qm", "不同的假证据")
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) != 0
    assert capsys.readouterr().out == ""
    untracked = tmp_path / "local-only.dat"
    untracked.write_bytes(raw)
    manifest.write_text(manifest.read_text().replace(source.name, untracked.name), encoding="utf-8")
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) != 0
    assert capsys.readouterr().out == ""
    assert {entry.name for entry in tmp_path.iterdir()} == {
        ".git",
        "evidence.json",
        "source.dat",
        "input.json",
        "local-only.dat",
    }


def test_command_rejects_changing_frozen_dataset_when_episode_ids_match(
    tmp_path, capsys, git_repository
):
    raw_sources = {
        "sample-list": ("evalsets/fixture/samples.toml", b'[[samples]]\nkey = "n5/E01"\n'),
        "statistics": (
            "evalsets/fixture/run/generation_stats.json",
            b'{"n5/E01":{"padded_shots":1}}',
        ),
        "board": (
            "evalsets/other/run/n5/E01.pristine.json",
            b'{"episode":{"episode_id":"E01", "scenes":[{"shots":[{}, {}]}]}}',
        ),
    }
    entries = []
    for key, (relative, raw) in raw_sources.items():
        file = tmp_path / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(raw)
        entries.append(
            {
                "id": key,
                "path": relative,
                "size_bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
        git_repository("add", relative)
    git_repository("commit", "-qm", "跨作品的隔离假证据")
    manifest = tmp_path / "input.json"
    manifest.write_text(
        json.dumps(
            {
                "sources": entries,
                "frozen_n5": [
                    {
                        "dataset_name": "fixture",
                        "samples_id": "sample-list",
                        "generation_stats_id": "statistics",
                        "storyboard_ids": {"n5/E01": "board"},
                    }
                ],
            }
        )
    )
    assert snapshot.main([str(manifest), "--root", str(tmp_path.resolve())]) != 0
    assert capsys.readouterr().out == ""
