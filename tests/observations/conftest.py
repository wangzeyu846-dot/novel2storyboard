"""观察记录使用独立虚构事件，不读取作品或模型回复。"""

import importlib
from copy import deepcopy
from types import SimpleNamespace

import pytest


@pytest.fixture
def api():
    try:
        modules = {
            name: importlib.import_module(f"novel2storyboard.observations.{name}")
            for name in ("models", "writer", "reader", "files")
        }
    except ModuleNotFoundError:
        pytest.fail("尚未实现独立观察记录基础", pytrace=False)
    return SimpleNamespace(**modules)


@pytest.fixture
def project_id():
    return "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def event_data(project_id):
    uid = "22222222-2222-4222-8222-222222222222"
    time = "2026-11-28T02:00:00Z"
    common = {
        "schemaVersion": 1,
        "eventId": "33333333-3333-4333-8333-333333333333",
        "projectId": project_id,
        "occurredAt": time,
        "producerVersion": "0.1.0",
        "source": "fixture",
        "recordingSessionId": uid,
    }
    unit = {"batchId": uid, "generationId": uid, "unitKey": "n5/E01", "node": "n5"}
    attempt = {
        **unit,
        "contentAttemptId": uid,
        "attemptIndex": 1,
        "model": "deepseek-flash",
        "promptVersion": 2,
    }
    call = {"logicalCallId": uid, "contentAttemptId": uid}
    author = {"operationId": uid, "action": "save", "targetKind": "shot", "targetId": "E01-S01-K01"}
    bodies = {
        "batch_started": {"batchId": uid, "jobId": uid, "trigger": "run"},
        "batch_finished": {"batchId": uid, "outcome": "completed"},
        "generation_started": {**unit, "trigger": "run"},
        "generation_finished": {
            **unit,
            "outcome": "saved",
            "elapsedMs": 10.0,
            "contentAttemptsStarted": 1,
            "contentAttemptsFinished": 1,
            "selectedContentAttemptId": uid,
            "repairFinished": True,
            "exhausted": False,
            "artifactSaved": True,
            "artifactRevision": "a" * 64,
            "fallbackUnitCount": 0,
            "fallbackShotCount": 0,
            "outputShotCount": 2,
            "fallbackReason": "none",
        },
        "content_attempt_started": attempt,
        "content_attempt_finished": {
            **attempt,
            "outcome": "checked",
            "programRepaired": False,
            "hardIssueCount": 0,
            "softIssueCount": 0,
            "problemCodes": [],
        },
        "logical_call_started": {**call, "startedAt": time},
        "logical_call_finished": {
            **call,
            "startedAt": time,
            "finishedAt": "2026-11-28T02:00:01Z",
            "requestCount": 3,
            "networkRetryCount": 2,
            "elapsedMs": 1000.0,
            "outcome": "returned",
        },
        "response_recorded": {
            **call,
            "responseId": uid,
            "legacyCall": "n5__E01.001.json",
            "usageAvailable": True,
            "inputTokens": 10,
            "outputTokens": 2,
            "estimatedCost": 0.000036,
            "currency": "CNY",
            "priceSnapshot": {"inputPerMillion": 2.0, "outputPerMillion": 8.0},
            "model": "deepseek-flash",
            "executionMode": "simulated",
        },
        "author_operation_started": author,
        "author_operation_finished": {**author, "outcome": "committed", "hasContentChange": True},
        "recording_gap": {"reason": "storage_failure", "droppedCount": 1},
    }

    def make(kind="logical_call_finished", **changes):
        return deepcopy({**common, "eventType": kind, **bodies[kind], **changes})

    return make


@pytest.fixture
def events_dir(tmp_path, project_id):
    return tmp_path / "observations" / "v1" / "projects" / project_id / "events"


@pytest.fixture
def recording(tmp_path, project_id):
    from uuid import uuid4

    def start():
        from novel2storyboard.observations.context import record_batch

        return record_batch(tmp_path, project_id, str(uuid4()), "run", source="fixture")

    return start


@pytest.fixture
def captured(tmp_path, project_id):
    from novel2storyboard.observations.reader import read_events

    def select(kind):
        result = read_events(tmp_path, project_id)
        assert result.state == "ok"
        return [e for e in result.events if e.event_type == kind]

    return select


@pytest.fixture
def network_client(config, monkeypatch):
    from novel2storyboard.pipeline.llm import OpenAICompatClient

    class Network:
        def __init__(self, replies, *, usage=True, sleep_hook=None, selected_config=config):
            self.replies = list(replies)
            self.requests = 0
            self.sleeps = []
            self.now = 0.0
            self.usage = usage
            self.sleep_hook = sleep_hook
            monkeypatch.setattr("time.monotonic", lambda: self.now)
            self.client = OpenAICompatClient(
                selected_config,
                {spec.api_key_env: "隔离假值" for spec in selected_config.models.values()},
                make_client=lambda *_: SimpleNamespace(
                    chat=SimpleNamespace(completions=SimpleNamespace(create=self.create))
                ),
                sleep=self.sleep,
                retryable=(ConnectionError,),
            )

        def create(self, **request):
            self.requests += 1
            self.now += 0.25
            reply = self.replies.pop(0)
            if isinstance(reply, BaseException):
                raise reply
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=20)
                if self.usage
                else None,
            )

        def sleep(self, seconds):
            self.sleeps.append(seconds)
            self.now += seconds
            if self.sleep_hook:
                self.sleep_hook()

    return Network


@pytest.fixture
def author_case(tmp_path, finished):
    """在隔离应用根内复用假模型产物，不跨目录导入测试模块。"""
    import shutil
    from pathlib import Path

    from novel2storyboard.pipeline.episode_io import load_episode
    from novel2storyboard.pipeline.store import RunStore
    from novel2storyboard.server.models import AdaptationParameters
    from novel2storyboard.server.projects import ProjectService
    from novel2storyboard.server.review1_service import Review1Service
    from novel2storyboard.server.review2_models import ShotEditValues
    from novel2storyboard.server.review2_service import Review2Service
    from novel2storyboard.server.snapshots import SnapshotService

    projects = ProjectService(tmp_path / "作者应用", Path("n2s.example.toml").resolve())
    preview = projects.preview("第一章 测试\n这是隔离的测试正文。")
    project = projects.create("作者记录验证", preview.preview_id, AdaptationParameters())
    directory = projects.root / "projects" / project.project_id
    shutil.copytree(finished[0].root, directory, dirs_exist_ok=True)
    store = RunStore(directory)
    snapshots = SnapshotService(
        projects,
        SimpleNamespace(current=lambda _: None, quotes=SimpleNamespace(is_busy=lambda: False)),
    )
    # 测试身份通过显式注入进入观察，不从作品内容推断来源。
    one = Review1Service(projects, snapshots, observation_source="fixture")
    two = Review2Service(projects, snapshots, observation_source="fixture")
    doc = load_episode(store, "n5/E01")
    shot = next(s for sc in doc.episode.scenes for s in sc.shots if s.characters and s.dialogues)
    values = ShotEditValues(
        **shot.model_dump(
            include={
                "summary",
                "shot_size",
                "camera_angle",
                "camera_movement",
                "beat",
                "keyframe",
                "action",
                "duration_sec",
            }
        ),
        characters=[
            {
                "character_id": c.character_id,
                "expression": c.expression,
                "pose_position": c.pose_position,
            }
            for c in shot.characters
        ],
        dialogues=[d.text for d in shot.dialogues],
    )
    return SimpleNamespace(
        projects=projects,
        store=store,
        snapshots=snapshots,
        one=one,
        two=two,
        pid=project.project_id,
        shot=shot,
        values=values,
    )


@pytest.fixture
def author_events(author_case):
    from novel2storyboard.observations.reader import read_events

    def select(kind="author_operation_finished"):
        result = read_events(author_case.projects.root, author_case.pid)
        assert result.state == "ok"
        return sorted(
            (e for e in result.events if e.event_type == kind), key=lambda e: e.occurred_at
        )

    return select
