"""给临时书架写入手算的看板场景，所有响应与网络结果都是虚构的。"""

import json
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from m4_seed import seed as seed_export

from novel2storyboard.eval.dashboard_snapshot import convert_snapshot
from novel2storyboard.observations.models import parse_event
from novel2storyboard.pipeline.config import load_config
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService

BEIJING = ZoneInfo("Asia/Shanghai")


def uid() -> str:
    return str(uuid4())


def utc_at(day: date, hour: int) -> str:
    return datetime.combine(day, time(hour), BEIJING).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Scene:
    """先写关联的元数据；历史 call 名称必须与新响应明示的引用逐字相同。"""

    def __init__(self, root: Path, pid: str, stamp: str):
        self.pid, self.stamp, self.session = pid, stamp, uid()
        self.events = root / "observations/v1/projects" / pid / "events"
        self.calls = root / "projects" / pid / "calls"
        self.sequence = 0

    def event(self, kind: str, **fields) -> None:
        event = parse_event(
            dict(
                schemaVersion=1,
                producerVersion="0.1.0",
                eventId=uid(),
                projectId=self.pid,
                source="desktop",
                recordingSessionId=self.session,
                occurredAt=self.stamp,
                eventType=kind,
                **fields,
            )
        )
        self.events.mkdir(parents=True, exist_ok=True)
        (self.events / f"{event.event_id}.json").write_text(event.model_dump_json(by_alias=True))

    def old_call(
        self, tokens_in: int, tokens_out: int, cost: float, seconds: float, model: str
    ) -> str:
        self.sequence += 1
        self.calls.mkdir(exist_ok=True)
        name = f"n5__E01.{self.sequence:03}.json"
        (self.calls / name).write_text(
            json.dumps(
                {
                    "kind": "call",
                    "node": "n5",
                    "model": model,
                    "input_tokens": tokens_in,
                    "output_tokens": tokens_out,
                    "cost": cost,
                    "seconds": seconds,
                }
            )
        )
        return name

    def author(self, action: str, changed: bool = True, outcome: str = "committed") -> None:
        fields = {
            "operationId": uid(),
            "targetKind": "episode" if action == "approve" else "shot",
            "targetId": "E01" if action == "approve" else "E01-S01-K01",
            "action": action,
        }
        self.event("author_operation_started", **fields)
        if outcome != "unfinished":
            self.event(
                "author_operation_finished",
                **fields,
                outcome=outcome,
                hasContentChange=changed if outcome == "committed" else None,
            )

    def generation(
        self,
        attempts: list[tuple[int, int | None]],
        *,
        elapsed: int = 2000,
        shots: int = 4,
        fallback: int = 0,
        unfinished: bool = False,
    ) -> None:
        """每次尝试明确 (实际请求数，硬问题数)；None 代表没有返回可校验内容。"""
        batch = uid()
        unit = {"batchId": batch, "generationId": uid(), "unitKey": "n5/E01", "node": "n5"}
        self.event("batch_started", batchId=batch, jobId=uid(), trigger="run")
        self.event("generation_started", **unit, trigger="run")
        last = None
        for i, (requests, issues) in enumerate(attempts, 1):
            last = uid()
            attempt = dict(
                **unit,
                contentAttemptId=last,
                attemptIndex=i,
                model="fixture-judge",
                promptVersion=1,
            )
            link = {"logicalCallId": uid(), "contentAttemptId": last}
            self.event("content_attempt_started", **attempt)
            self.event("logical_call_started", **link, startedAt=self.stamp)
            if unfinished:
                return
            self.event(
                "logical_call_finished",
                **link,
                startedAt=self.stamp,
                finishedAt=self.stamp,
                requestCount=requests,
                networkRetryCount=max(0, requests - 1),
                elapsedMs=1000,
                outcome="failed" if issues is None else "returned",
            )
            if issues is not None:
                name = self.old_call(1000, 500, 0.006, (self.sequence + 1) / 5, "fixture-judge")
                self.event(
                    "response_recorded",
                    **link,
                    responseId=uid(),
                    legacyCall=name,
                    usageAvailable=True,
                    inputTokens=1000,
                    outputTokens=500,
                    estimatedCost=0.006,
                    priceSnapshot={"inputPerMillion": 2, "outputPerMillion": 8},
                    currency="CNY",
                    model="fixture-judge",
                    executionMode="real",
                )
            self.event(
                "content_attempt_finished",
                **attempt,
                outcome="unchecked" if issues is None else "checked",
                programRepaired=None if issues is None else False,
                hardIssueCount=issues,
                softIssueCount=None if issues is None else 0,
                problemCodes=["schema"] if issues else [],
            )
        saved = all(issues is not None for _, issues in attempts)
        repaired = bool(attempts) and saved
        self.event(
            "generation_finished",
            **unit,
            outcome="saved" if saved else "failed",
            elapsedMs=elapsed,
            contentAttemptsStarted=len(attempts),
            contentAttemptsFinished=len(attempts),
            selectedContentAttemptId=last if saved else None,
            repairFinished=repaired,
            exhausted=False if repaired else None,
            artifactSaved=saved,
            artifactRevision="a" * 64 if saved else None,
            fallbackUnitCount=int(fallback > 0) if saved else None,
            fallbackShotCount=fallback if saved else None,
            outputShotCount=shots if saved else None,
            fallbackReason=(
                "upstream_placeholder" if not attempts else "invalid_shots" if fallback else "none"
            )
            if saved
            else None,
        )
        self.event(
            "batch_finished",
            batchId=batch,
            outcome="completed" if saved else "failed",
            failureReason=None if saved else "model_failure",
        )


def seed_evaluation(directory: Path) -> None:
    groups = []
    for name, version, status, scores in [
        ("联调有效评分", 2, "ok", [5, 4, 2]),
        ("联调全部排除", 2, "degraded", [5, 3]),
        ("联调缺评分卡", None, "ok", [4]),
    ]:
        groups.append(
            {
                "identity": {
                    "dataset_name": name,
                    "node": "n2",
                    "rubric_version": version,
                    "experiment": "fixture",
                    "repeat": 1,
                },
                "variant": "frozen",
                "judge_node": "judge",
                "source_ids": ["fixture"],
                "samples": [
                    {"sample_id": f"case-{i}", "status": status, "scores": {"basis_honesty": score}}
                    for i, score in enumerate(scores, 1)
                ],
            }
        )
    evidence = json.dumps(groups, ensure_ascii=False, sort_keys=True).encode("utf-8")
    summary = convert_snapshot(groups, {"fixture": evidence})
    directory.mkdir(exist_ok=True, parents=True)
    with (directory / "dashboard-summary.json").open("x", encoding="utf-8") as target:
        target.write(summary.model_dump_json(indent=2))


def seed(root: Path, evaluation: Path) -> dict:
    if (root / "projects").exists() or (root / "projects.json").exists():
        raise ValueError("只允许在尚无作品的隔离目录预置看板数据")
    config = root / "n2s.toml"
    if not all(
        m.base_url.startswith("http://127.0.0.1:") for m in load_config(config).models.values()
    ):
        raise ValueError("联调配置必须使用回环地址")
    today = datetime.now(BEIJING).date()
    previous = today - timedelta(days=1)
    older = today - timedelta(days=8)
    result = seed_export(root)
    service = ProjectService(root, config)
    preview = service.preview("第一章 隔离书架\n本段是自动化测试使用的原创短句。")
    for key, label in (
        ("newId", "新观察"),
        ("oldId", "旧调用"),
        ("mixedId", "新旧混合"),
        ("emptyId", "尚未记录"),
        ("brokenId", "不可读"),
        ("incompleteId", "缺少终态"),
    ):
        result[key] = service.create(
            "联调·" + label, preview.preview_id, AdaptationParameters()
        ).project_id

    new = Scene(root, result["newId"], utc_at(older, 23))
    new.author("delete")
    new.stamp = utc_at(previous, 23)
    new.generation([(1, 0)])
    new.stamp = utc_at(today, 0)
    new.generation([(2, 1), (1, 0)], elapsed=8000, fallback=1)
    new.generation([], elapsed=1000, shots=2, fallback=2)
    new.generation([(2, None)])
    new.generation([(0, None)])
    new.author("save")
    new.author("save", changed=False)
    new.author("save", outcome="failed")
    new.author("handle")
    new.author("approve", changed=False)

    old = Scene(root, result["oldId"], utc_at(today, 0))
    old.old_call(40, 20, 0.4000125, 0.8, "legacy-model")
    old.old_call(60, 0, 0.5999875, 1.2, "legacy-second")
    (old.calls / "n5__E01.003.json").write_text(
        json.dumps(
            {
                "kind": "summary",
                "attempts": [[{"code": "schema", "where": "shot", "message": "虚构问题"}], []],
                "exhausted": False,
            }
        )
    )
    mixed = Scene(root, result["mixedId"], utc_at(today, 0))
    mixed.generation([(1, 0)])
    mixed.old_call(160, 80, 0.25, 0.75, "legacy-model")
    interrupted = Scene(root, result["incompleteId"], utc_at(today, 0))
    interrupted.generation([(1, None)], unfinished=True)
    interrupted.author("save", outcome="unfinished")
    (root / "projects" / result["brokenId"] / "state.json").write_text("{")

    seed_evaluation(evaluation)
    result.update(
        today=today.isoformat(), previousDay=previous.isoformat(), olderDay=older.isoformat()
    )
    return result


if __name__ == "__main__":
    print(
        json.dumps(
            seed(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()), ensure_ascii=False
        )
    )
