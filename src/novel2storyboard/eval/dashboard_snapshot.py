"""从固定证据离线生成看板摘要。命令只向标准输出写入，不执行评测。"""

import argparse
import hashlib
import json
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from novel2storyboard.server.dashboard_evaluation import (
    EXCLUDED_SCORES,
    MISSING_EVIDENCE,
    MISSING_IDENTITY,
    NO_PAIRS,
    NO_SAMPLES,
    PROGRAM_KEYS,
    SCORE_KEYS,
    SCORING_IDENTITY_FIELDS,
    CalibrationKind,
    EvaluationGroup,
    EvaluationIdentity,
    EvaluationMetric,
    EvaluationSnapshot,
    EvaluationVariant,
    JudgeNode,
    Positive,
    SnapshotSource,
    can_display_judge,
)

_RETRY = "generation_retry_rate"
_FIRST_PASS = "generation_first_pass_rate"


class ScoreEvidence(BaseModel):
    model_config = ConfigDict(strict=True)

    sample_id: str = Field(min_length=1, max_length=256)
    scores: dict[str, Any] = Field(default_factory=dict)


class SampleEvidence(ScoreEvidence):
    dataset_name: str | None = None
    dataset_fingerprint: str | None = None
    node: str | None = None
    rubric_version: Positive | None = None
    rubric_fingerprint: str | None = None
    experiment: str | None = None
    variant: EvaluationVariant | None = None
    judge_node: JudgeNode | None = None
    repeat: Positive | None = None
    status: str | None = None
    program: dict[str, dict[str, Any]] = Field(default_factory=dict)
    summary: dict[str, Any] | None = None


class GroupEvidence(BaseModel):
    model_config = ConfigDict(strict=True)

    identity: EvaluationIdentity
    variant: EvaluationVariant | None = None
    judge_node: JudgeNode | None = None
    calibration_kind: CalibrationKind | None = None
    source_ids: list[str] = Field(min_length=1)
    samples: list[SampleEvidence] | None = None
    annotation_identity: EvaluationIdentity | None = None
    annotations: list[ScoreEvidence] | None = None


class FrozenN5Evidence(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    dataset_name: str
    samples_id: str
    generation_stats_id: str
    storyboard_ids: dict[str, str]


def _valid_count(value: object, minimum: int = 0, maximum: int = 1_000_000_000) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _counts(sample: SampleEvidence, key: str) -> tuple[int, int] | None:
    if key not in (_RETRY, _FIRST_PASS):
        data = sample.program.get(key, {})
        numerator, denominator = data.get("numerator"), data.get("denominator")
        if _valid_count(denominator) and _valid_count(numerator, maximum=denominator):
            return numerator, denominator
        return None
    summary = sample.summary or {}
    attempts, first_pass = summary.get("attempt_count"), summary.get("first_pass")
    if not _valid_count(attempts) or type(first_pass) is not bool:
        return None
    if first_pass and attempts != 1:
        return None
    return (int(attempts > 1 if key == _RETRY else first_pass), int(attempts > 0))


def _unknown(reason: str = MISSING_EVIDENCE, excluded: int | None = None) -> EvaluationMetric:
    return EvaluationMetric(state="unknown", reason=reason, excluded_count=excluded)


def _observed(numerator: int, denominator: int, excluded: int) -> EvaluationMetric:
    return EvaluationMetric(
        state="ok" if denominator else "empty",
        numerator=numerator,
        denominator=denominator,
        excluded_count=excluded,
        reason=None if denominator else NO_SAMPLES,
    )


def _program(key: str, samples: list[SampleEvidence] | None) -> EvaluationMetric:
    if samples is None:
        return _unknown()
    counts = [count for sample in samples if (count := _counts(sample, key)) is not None]
    numerator = sum(count[0] for count in counts)
    denominator = sum(count[1] for count in counts)
    excluded = len(samples) - len(counts)
    if excluded and (key in (_RETRY, _FIRST_PASS) or not denominator):
        return _unknown(excluded=excluded)
    if excluded:
        return EvaluationMetric(
            state="partial",
            numerator=numerator,
            denominator=denominator,
            excluded_count=excluded,
            reason=MISSING_EVIDENCE,
        )
    return _observed(numerator, denominator, 0)


def _require_unique_samples(rows: Iterable[ScoreEvidence]) -> None:
    seen = set()
    for row in rows:
        if row.sample_id in seen:
            raise ValueError("同组存在重复样本，无法确认评分配对。")
        seen.add(row.sample_id)


def _scores(rows: Iterable[ScoreEvidence], key: str) -> dict[str, int]:
    return {
        row.sample_id: score
        for row in rows
        if _valid_count(score := row.scores.get(key), minimum=1, maximum=5)
    }


def _judge_mean(scores: dict[str, int], sample_count: int) -> EvaluationMetric:
    total, valid = sum(scores.values()), len(scores)
    if excluded := sample_count - valid:
        return EvaluationMetric(
            state="partial",
            numerator=total,
            denominator=valid,
            excluded_count=excluded,
            reason=EXCLUDED_SCORES,
        )
    return _observed(total, valid, 0)


def _agreement(judge: dict[str, int], annotations: dict[str, int]) -> tuple[EvaluationMetric, ...]:
    matches = judge.keys() & annotations.keys()
    excluded = len(judge.keys() ^ annotations.keys())
    if not matches:
        empty = EvaluationMetric(
            state="unrecorded",
            numerator=0,
            denominator=0,
            excluded_count=excluded,
            reason=NO_PAIRS,
        )
        return empty, empty
    distances = [abs(judge[key] - annotations[key]) for key in matches]
    return tuple(
        _observed(sum(distance <= gap for distance in distances), len(matches), excluded)
        for gap in (0, 1)
    )


def _group(evidence: GroupEvidence, sources: Mapping[str, SnapshotSource]) -> EvaluationGroup:
    identity, samples, annotations = evidence.identity, evidence.samples, evidence.annotations
    _require_unique_samples(samples or [])
    _require_unique_samples(annotations or [])
    labels = {
        **identity.model_dump(),
        "variant": evidence.variant,
        "judge_node": evidence.judge_node,
    }
    for row in samples or ():
        if any(getattr(row, key) != labels[key] for key in row.model_fields_set & labels.keys()):
            raise ValueError("逐条记录的身份与所属评测组不一致")
    judge_allowed = can_display_judge(identity, evidence.variant)
    pairing_identity = all(getattr(identity, key) is not None for key in SCORING_IDENTITY_FIELDS)
    pairing_fields = (*SCORING_IDENTITY_FIELDS, "node", "annotation_source")
    matching_annotation = identity.annotation_source is not None and all(
        getattr(identity, key) == getattr(evidence.annotation_identity, key, None)
        for key in pairing_fields
        if key != "judge_model"
    )
    judge, exact, within_one = {}, {}, {}
    for key in SCORE_KEYS.get(identity.node, ()):
        scores = _scores((sample for sample in samples or () if sample.status == "ok"), key)
        if judge_allowed and samples is not None:
            judge[key] = _judge_mean(scores, len(samples))
        else:
            judge[key] = _unknown(MISSING_EVIDENCE if judge_allowed else MISSING_IDENTITY)
        if not pairing_identity or samples is None:
            exact[key] = within_one[key] = _unknown(
                MISSING_EVIDENCE if pairing_identity else MISSING_IDENTITY
            )
        elif evidence.calibration_kind == "judge_repeat":
            exact[key] = within_one[key] = _unknown(MISSING_EVIDENCE)
        elif not matching_annotation or annotations is None:
            reason = MISSING_EVIDENCE if matching_annotation else MISSING_IDENTITY
            exact[key] = within_one[key] = _unknown(reason)
        else:
            exact[key], within_one[key] = _agreement(scores, _scores(annotations, key))
    return EvaluationGroup(
        identity=identity,
        variant=evidence.variant,
        judge_node=evidence.judge_node,
        calibration_kind=evidence.calibration_kind,
        sample_count=None if samples is None else len(samples),
        source_sha256s=sorted({sources[key].sha256 for key in evidence.source_ids}),
        program={key: _program(key, samples) for key in PROGRAM_KEYS.get(identity.node, ())},
        judge=judge,
        exact=exact,
        within_one=within_one,
    )


def _frozen_n5(spec: FrozenN5Evidence, sources: Mapping[str, bytes]) -> GroupEvidence:
    # 冻结文件缺少 summary 是否存在的标记，所以这里只用能核实的实际补齐镜头数。
    manifest = tomllib.loads(sources[spec.samples_id].decode("utf-8"))
    stats = json.loads(sources[spec.generation_stats_id])
    keys = [row["key"] for row in manifest["samples"] if row["key"].startswith("n5/")]
    if set(keys) != spec.storyboard_ids.keys():
        raise ValueError("原版分镜清单与冻结评测样本不一致。")
    samples = []
    for key in keys:
        episode = json.loads(sources[spec.storyboard_ids[key]])["episode"]
        if key != f"n5/{episode['episode_id']}":
            raise ValueError("原版分镜编号与冻结评测样本不一致。")
        lists = [scene["shots"] for scene in episode["scenes"]]
        if any(not isinstance(shots, list) for shots in lists):
            raise ValueError("原版分镜的镜头必须是数组。")
        shots = sum(map(len, lists))
        counts = {"numerator": stats.get(key, {}).get("padded_shots"), "denominator": shots}
        samples.append(SampleEvidence(sample_id=key, program={"padded_shot_ratio": counts}))
    return GroupEvidence(
        identity=EvaluationIdentity(dataset_name=spec.dataset_name, node="n5"),
        source_ids=[spec.samples_id, spec.generation_stats_id, *spec.storyboard_ids.values()],
        samples=samples,
    )


def convert_snapshot(
    groups: Iterable[dict[str, Any]],
    sources: Mapping[str, bytes],
    *,
    frozen_n5: Iterable[dict[str, Any]] = (),
) -> EvaluationSnapshot:
    """分别汇总已核对的证据组。文件摘要始终独立于历史评测身份。"""
    fingerprints = {
        key: SnapshotSource(sha256=hashlib.sha256(raw).hexdigest(), size_bytes=len(raw))
        for key, raw in sources.items()
    }
    evidence = [GroupEvidence.model_validate(group) for group in groups]
    try:
        evidence.extend(
            _frozen_n5(FrozenN5Evidence.model_validate(spec), sources) for spec in frozen_n5
        )
        summaries = [_group(group, fingerprints) for group in evidence]
    except KeyError:
        raise ValueError("评测证据不完整或引用了未提供的输入。") from None
    used = {fingerprint for group in summaries for fingerprint in group.source_sha256s}
    by_hash = {source.sha256: source for source in fingerprints.values() if source.sha256 in used}
    return EvaluationSnapshot(
        schemaVersion=1,
        sources=[by_hash[key] for key in sorted(by_hash)],
        groups=summaries,
    )


def _git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ).stdout


def _fixed_sources(root: Path, entries: list[dict[str, Any]]) -> dict[str, bytes]:
    commit = _git(root, "rev-parse", "--verify", "HEAD^{commit}").decode("ascii").strip()
    sources = {}
    for entry in entries:
        filename = entry["path"]
        relative = PurePosixPath(filename)
        size = entry["size_bytes"]
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.as_posix() != filename
            or not _valid_count(size, maximum=16 * 1024 * 1024)
            or entry["id"] in sources
        ):
            raise ValueError("固定输入清单含无效条目。")
        item = _git(
            root, "--literal-pathspecs", "ls-tree", "--full-tree", "-z", commit, "--", filename
        )
        info = item.split(b"\t", 1)[0].split()
        if (
            len(info) != 3
            or info[0] not in (b"100644", b"100755")
            or not item.endswith(b"\t" + filename.encode("utf-8") + b"\x00")
        ):
            raise ValueError("固定输入必须是指定提交中的普通文件。")
        blob = info[2].decode("ascii")
        if int(_git(root, "cat-file", "-s", blob)) != size:
            raise ValueError("固定输入大小与清单不符。")
        raw = _git(root, "cat-file", "blob", blob)
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError("固定输入指纹与清单不符。")
        sources[entry["id"]] = raw
    return sources


def _check_frozen_paths(specs: list[dict[str, Any]], entries: list[dict[str, Any]]) -> None:
    paths = {entry["id"]: entry["path"] for entry in entries}
    for spec in specs:
        base = f"evalsets/{spec['dataset_name']}"
        expected = {
            spec["samples_id"]: f"{base}/samples.toml",
            spec["generation_stats_id"]: f"{base}/run/generation_stats.json",
        }
        expected.update(
            {
                source: f"{base}/run/{key}.pristine.json"
                for key, source in spec["storyboard_ids"].items()
            }
        )
        if len(expected) != len(spec["storyboard_ids"]) + 2 or any(
            paths.get(source) != filename for source, filename in expected.items()
        ):
            raise ValueError("冻结 N5 的证据必须来自同一评测集的指定文件。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用固定输入离线转换评测摘要并写到标准输出。")
    parser.add_argument("manifest", type=Path, help="经核对的固定输入与分组证据清单（JSON）")
    parser.add_argument("--root", type=Path, required=True, help="读取其 HEAD 已提交文件的仓库")
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest.read_bytes())
        if set(manifest) - {"sources", "group_ids", "frozen_n5"}:
            raise ValueError("清单只能引用固定证据与原版 N5 分组。")
        entries, frozen_n5 = manifest["sources"], manifest.get("frozen_n5", [])
        _check_frozen_paths(frozen_n5, entries)
        sources = _fixed_sources(args.root, entries)
        groups = []
        for source_id in manifest.get("group_ids", []):
            for group in json.loads(sources[source_id]):
                groups.append({**group, "source_ids": [source_id, *group["source_ids"]]})
        snapshot = convert_snapshot(groups, sources, frozen_n5=frozen_n5)
    except (
        AttributeError,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        RecursionError,
        subprocess.CalledProcessError,
    ):
        # 清单或源若含私有内容，错误信息也只报告固定文字。
        print("评测摘要转换失败，请核对固定输入、指纹和证据格式。", file=sys.stderr)
        return 1
    print(snapshot.model_dump_json(by_alias=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
