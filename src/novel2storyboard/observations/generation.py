"""从实际生成、检查和完整保存边界取得事实，不从历史文件倒推。"""

from __future__ import annotations

import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING

from pydantic import BaseModel

from .context import Batch, current, failure_reason, isolated, model_name, uid
from .problems import problem_code

if TYPE_CHECKING:
    from novel2storyboard.pipeline.config import PipelineConfig
    from novel2storyboard.pipeline.repair import RepairOutcome
    from novel2storyboard.schema.common import ValidationIssue

    from .network import LogicalCall


class Generation:
    def __init__(self, batch: Batch, key: str):
        self.batch, self.key = batch, key
        self.fields = {
            "batchId": batch.batch_id,
            "generationId": uid(),
            "unitKey": key,
            "node": key.split("/")[0],
        }
        self.started = time.monotonic()
        self.attempts: list[ContentAttempt] = []
        self.attempt: ContentAttempt | None = None
        self.repair_finished = False
        self.exhausted: bool | None = None
        self.prompt_version: int | None = None
        self.selected: str | None = None
        self.artifact: dict[str, object] = {
            "artifactRevision": None,
            "fallbackUnitCount": None,
            "fallbackShotCount": None,
            "outputShotCount": None,
            "fallbackReason": None,
        }
        self.saved = False

    def finish(self, outcome: str) -> None:
        self.batch.emit(
            "generation_finished",
            **self.fields,
            outcome=outcome,
            elapsedMs=max(0.0, (time.monotonic() - self.started) * 1000),
            contentAttemptsStarted=len(self.attempts),
            contentAttemptsFinished=sum(a.finished for a in self.attempts),
            selectedContentAttemptId=self.selected,
            repairFinished=self.repair_finished,
            exhausted=self.exhausted,
            artifactSaved=self.saved,
            **self.artifact,
        )


@isolated
def _start(key: str) -> Generation | None:
    batch = current.get()
    if batch is None:
        return None
    generation = Generation(batch, key)
    batch.generation = generation
    batch.emit("generation_started", **generation.fields, trigger=batch.trigger)
    return generation


@isolated
def _finish(generation: Generation, error: Exception | None = None) -> None:
    if error is None and not generation.saved:
        generation.batch.incomplete = True
        return  # 业务已返回，但观察事实缺失；保留未知，不能伪报业务失败。
    if error is not None:
        generation.batch.failure = failure_reason(error)
    generation.finish("saved" if generation.saved else "failed")


@contextmanager
def observe_generation(key: str) -> Iterator[None]:
    generation = _start(key)
    try:
        yield
    except Exception as error:
        if generation is not None:
            _finish(generation, error)
        raise
    else:
        if generation is not None:
            _finish(generation)
    finally:
        if generation is not None:
            generation.batch.generation = None


def active_generation() -> Generation | None:
    batch = current.get()
    return batch.generation if batch is not None else None


class ContentAttempt:
    def __init__(self, generation: Generation, index: int, model: str, version: int):
        self.generation = generation
        self.id = uid()
        self.fields = {
            **generation.fields,
            "contentAttemptId": self.id,
            "attemptIndex": index,
            "model": model_name(model),
            "promptVersion": version,
        }
        self.finished = False
        self.repaired = False
        self.call: LogicalCall | None = None

    def finish(
        self, hard: Sequence[ValidationIssue] | None, soft: Sequence[ValidationIssue]
    ) -> None:
        checked = hard is not None
        # 只传有限类别；未知的内部 code 也不能成为字符串扩展通道。
        codes = sorted({problem_code(i.code) for i in [*(hard or []), *soft]})
        self.generation.batch.emit(
            "content_attempt_finished",
            **self.fields,
            outcome="checked" if checked else "unchecked",
            programRepaired=self.repaired if checked else None,
            hardIssueCount=len(hard) if checked else None,
            softIssueCount=len(soft) if checked else None,
            problemCodes=codes,
        )
        self.finished = True


@isolated
def _start_attempt(node: str, index: int, config: PipelineConfig) -> ContentAttempt | None:
    generation = active_generation()
    if generation is None:
        return None
    from novel2storyboard.pipeline.repair import load_prompt

    version = generation.prompt_version or load_prompt(node)[0]
    attempt = ContentAttempt(generation, index, config.model_for(node).name, version)
    generation.attempt = attempt
    generation.attempts.append(attempt)
    generation.batch.emit("content_attempt_started", **attempt.fields)
    return attempt


@contextmanager
def observe_content(node: str, index: int, config: PipelineConfig) -> Iterator[None]:
    attempt = _start_attempt(node, index, config)
    try:
        yield
    except Exception:
        if attempt is not None and not attempt.finished:
            checked_content(None, [])
        raise
    finally:
        if attempt is not None:
            attempt.generation.attempt = None


def active_attempt() -> ContentAttempt | None:
    generation = active_generation()
    return generation.attempt if generation is not None else None


@isolated
def checked_content(
    hard: Sequence[ValidationIssue] | None, soft: Sequence[ValidationIssue]
) -> None:
    attempt = active_attempt()
    if attempt is not None:
        attempt.finish(hard, soft)


@isolated
def program_repaired(changed: bool = True) -> None:
    attempt = active_attempt()
    if attempt is not None and changed:
        attempt.repaired = True


@isolated
def prompt_loaded(node: str, version: int) -> None:
    generation = active_generation()
    if (
        generation is not None
        and generation.fields["node"] == node
        and generation.prompt_version is None
    ):
        generation.prompt_version = version


@isolated
def repair_completed(outcome: RepairOutcome) -> None:
    generation = active_generation()
    if generation is not None:
        generation.repair_finished, generation.exhausted = True, outcome.exhausted
        if outcome.selected_attempt is not None:
            generation.selected = generation.attempts[outcome.selected_attempt - 1].id


@isolated
def partial_content_selected(artifact: BaseModel, index: int) -> None:
    generation = active_generation()
    if generation is not None and any(
        shot.status != "needs_human" for scene in artifact.episode.scenes for shot in scene.shots
    ):
        generation.selected = generation.attempts[index - 1].id


@isolated
def artifact_saved(key: str, artifact: BaseModel, revision: str, degraded: bool) -> None:
    generation = active_generation()
    if generation is None or generation.key != key:
        return
    fallback_shots = output_shots = None
    fallback = int(degraded)
    reason = "repair_exhausted" if fallback else "none"
    if key.startswith("n5/"):
        shots = [s for scene in artifact.episode.scenes for s in scene.shots]
        output_shots = len(shots)
        fallback_shots = sum(s.status == "needs_human" for s in shots)
        fallback = int(fallback_shots > 0)
        reason = (
            "none"
            if not fallback
            else "upstream_placeholder"
            if not generation.repair_finished
            else "repair_exhausted"
            if fallback_shots == output_shots
            else "invalid_shots"
        )
    generation.artifact = {
        "artifactRevision": revision,
        "fallbackUnitCount": fallback,
        "fallbackShotCount": fallback_shots,
        "outputShotCount": output_shots,
        "fallbackReason": reason,
    }
    generation.saved = True
