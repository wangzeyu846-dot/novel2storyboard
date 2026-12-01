"""合同样例全部来自临时作品与假模型，费用数字仅为测试值。"""

import shutil
from dataclasses import asdict
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from novel2storyboard.pipeline.nodes.n4_script import Script as StoredScript
from novel2storyboard.pipeline.store import script_key
from novel2storyboard.server import models, read_models, shot_models
from novel2storyboard.server.views.episode import episode_view
from novel2storyboard.server.views.review1 import review1_view


@pytest.fixture
def review2_http(review2_storage_case, monkeypatch):
    from starlette.testclient import TestClient

    from novel2storyboard.server.app import create_app

    projects, store, shot, values = review2_storage_case
    for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    app = create_app(
        "test-token",
        app_data_dir=projects.root,
        default_config_path=Path(__file__).parents[2] / "n2s.example.toml",
        client_factory=lambda _: pytest.fail("审核操作不得创建模型客户端"),
    )
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        yield app, client, store.root.name, store, shot, values.model_dump(mode="json")


@pytest.fixture
def review1_http(review1_storage_case, monkeypatch):
    from starlette.testclient import TestClient

    from novel2storyboard.server.app import create_app

    projects, store = review1_storage_case
    for name in ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    app = create_app(
        "test-token",
        app_data_dir=projects.root,
        default_config_path=Path(__file__).parents[2] / "n2s.example.toml",
        client_factory=lambda _: pytest.fail("审核操作不得创建模型客户端"),
    )
    with TestClient(app, headers={"Authorization": "Bearer test-token"}) as client:
        yield app, client, store.root.name, store


@pytest.fixture(params=["staged_store", "finished"], ids=["首次确认", "再次确认"])
def review1_storage_case(request, tmp_path):
    from novel2storyboard.pipeline.store import RunStore
    from novel2storyboard.server.models import AdaptationParameters
    from novel2storyboard.server.projects import ProjectService

    previous = request.getfixturevalue(request.param)
    previous = previous[0] if request.param == "finished" else previous
    public = Path(__file__).parents[2] / "n2s.example.toml"
    service = ProjectService(tmp_path / "应用数据", public)
    preview = service.preview("第一章 测试\n这是一段隔离测试正文。")
    project = service.create("暂存验证", preview.preview_id, AdaptationParameters())
    directory = service.root / "projects" / project.project_id
    shutil.copytree(previous.root, directory, dirs_exist_ok=True)
    store = RunStore(directory)
    store.record_call("storage", {"cost": 0.1})
    return service, store


@pytest.fixture
def storage_bytes():
    def capture(root):
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    return capture


@pytest.fixture
def review2_storage_case(board_edit, tmp_path):
    from novel2storyboard.pipeline.store import RunStore
    from novel2storyboard.server.models import AdaptationParameters
    from novel2storyboard.server.projects import ProjectService

    previous, _, shot, values = board_edit
    public = Path(__file__).parents[2] / "n2s.example.toml"
    service = ProjectService(tmp_path / "分镜应用数据", public)
    preview = service.preview("第一章 测试\n这是一段隔离测试正文。")
    project = service.create("分镜暂存验证", preview.preview_id, AdaptationParameters())
    directory = service.root / "projects" / project.project_id
    shutil.copytree(previous.root, directory, dirs_exist_ok=True)
    return service, RunStore(directory), shot, values


@pytest.fixture
def review2_publication(source, config, apply_review2):
    def prepare(case, operation):
        import json

        from novel2storyboard.pipeline.review import confirm_review2
        from novel2storyboard.server.review2_store import Review2WriteStore

        service, store, shot, values = case
        buffer = Review2WriteStore(store, "E01")
        if operation == "approve":
            assert confirm_review2(buffer, "E01", source, config).ok
        else:
            values = values.model_copy(update={"summary": "作者修改后的镜头内容"})
            assert not apply_review2(operation, buffer, shot.shot_id, values)
        changes = buffer.changes()
        index = json.loads(service.index.path.read_bytes())
        index["projects"][0]["updated_at"] = "2026-11-24T16:00:00+08:00"
        changes[service.index.path] = json.dumps(index, ensure_ascii=False).encode()
        return buffer, changes

    return prepare


@pytest.fixture
def board_edit(finished):
    """取一个有角色和台词的当前镜头，编辑值独立于随后读盘的对象。"""
    from novel2storyboard.pipeline.episode_io import load_episode
    from novel2storyboard.server.review2_models import ShotEditValues

    store, _ = finished
    doc = load_episode(store, "n5/E01")
    shot = next(
        s for scene in doc.episode.scenes for s in scene.shots if s.characters and s.dialogues
    )
    values = ShotEditValues(
        summary=shot.summary,
        shot_size=shot.shot_size,
        camera_angle=shot.camera_angle,
        camera_movement=shot.camera_movement,
        beat=shot.beat,
        keyframe=shot.keyframe,
        action=shot.action,
        duration_sec=shot.duration_sec,
        characters=[
            {
                "characterId": c.character_id,
                "expression": c.expression,
                "posePosition": c.pose_position,
            }
            for c in shot.characters
        ],
        dialogues=[d.text for d in shot.dialogues],
    )
    return store, doc, shot, values


@pytest.fixture
def apply_review2(source, config):
    def apply(operation, store, shot_id, values=None, *, episode_id="E01"):
        from novel2storyboard.server import review2_changes

        if operation == "edit":
            return review2_changes.edit_episode_shot(
                store, episode_id, shot_id, values, source, config
            )
        method = getattr(review2_changes, f"{operation}_episode_shot")
        return method(store, episode_id, shot_id, source, config)

    return apply


@pytest.fixture
def apply_review1(staged_store, source):
    def apply(data):
        from novel2storyboard.server.review1_changes import apply_review1_change
        from novel2storyboard.server.review1_models import Review1Change

        change = TypeAdapter(Review1Change).validate_python(data)
        return apply_review1_change(staged_store, source, change)

    return apply


@pytest.fixture
def review1_disk(staged_store):
    def snapshot():
        return {
            p.relative_to(staged_store.root): p.read_bytes()
            for p in staged_store.root.rglob("*")
            if p.is_file()
        }

    return snapshot


@pytest.fixture
def review1_changes():
    return [
        {
            "kind": "upsertPlotPoint",
            "chapter": 1,
            "plotPointId": None,
            "values": {
                "summary": "作者补充的情节点",
                "paragraphs": [1, 2],
                "importance": "core",
                "characters": ["林晚"],
                "location": None,
            },
        },
        {"kind": "deletePlotPoint", "chapter": 1, "plotPointId": "P01-02"},
        {
            "kind": "updateCharacter",
            "characterId": "C01",
            "values": {
                "name": "林晚",
                "aliases": ["太太"],
                "role": "protagonist",
                "appearance": "黑色长发",
                "appearanceBasis": "from_text",
                "defaultOutfit": "浅色长裙",
                "outfitBasis": "inferred",
                "personality": None,
            },
        },
        {
            "kind": "updateLocation",
            "locationId": "L01",
            "values": {
                "name": "书房",
                "aliases": [],
                "description": "亮着一盏台灯",
                "descriptionBasis": "from_text",
            },
        },
        {
            "kind": "updateEpisode",
            "episodeId": "E01",
            "values": {
                "title": "雨夜",
                "synopsis": "林晚回来找信。",
                "hook": "信是谁留下的？",
                "plotPointIds": ["P01-03"],
            },
        },
        {"kind": "updateDecision", "plotPointId": "P01-02", "decision": "keep", "mergedInto": None},
    ]


@pytest.fixture
def contract_examples(finished, source, config):
    store, _ = finished
    review = asdict(review1_view(store, source, config))
    review["characters"][0]["unsupported"] = {"default_outfit": ["没有出处的衣着"]}
    review["issues"] = [
        {
            "code": "invalid_field",
            "where": "n1/ch01.plot_points[0].plot_point_id",
            "message": "情节点编号有误。",
        }
    ]
    episode = asdict(episode_view(store, "E01", source, config))
    episode["shots"][0]["placeholders"] = ["characters[0].pose_position"]
    job = models.JobSnapshot(
        job_id="job_1",
        project_id="project_1",
        action="run",
        state="stop_requested",
        current_key="n1/ch01",
        last_seq=2,
        ran=[],
        skipped=[],
        spent_yuan=0,
        stopped_at=None,
        message="当前产物完成后停止。",
        issues=[],
    )
    parameters = models.AdaptationParameters()
    project = models.ProjectSummary(
        project_id="project_1",
        name="测试作品",
        is_example=False,
        read_only=False,
        chapter_count=3,
        episode_count=None,
        stage="new",
        stage_label="待运行",
        spent_yuan=None,
        cost_source="unavailable",
        updated_at="2026-11-22T10:00:00+08:00",
    )
    return {
        "AdaptationParameters": parameters,
        "ApiResult<AdaptationParameters>": models.ApiSuccess(data=parameters),
        "ProjectSummary": project,
        "ImportPreview": models.ImportPreview(
            preview_id="preview_1",
            display_name=None,
            chapter_count=len(source.chapters),
            paragraph_count=sum(len(c.paragraphs) for c in source.chapters),
            char_count=sum(c.char_count() for c in source.chapters),
            chapters=[
                models.ChapterPreview(
                    chapter=c.chapter,
                    title=c.title,
                    paragraph_count=len(c.paragraphs),
                    char_count=c.char_count(),
                )
                for c in source.chapters
            ],
        ),
        "CreateProjectInput": models.CreateProjectInput(
            name="测试作品",
            preview_id="preview_1",
            parameters=parameters,
        ),
        "ProjectOverview": models.ProjectOverview(
            project=project,
            parameters=parameters,
            active_job_id=None,
            can_run=True,
            can_edit_parameters=True,
            blocked_issues=[],
            steps=[
                models.PipelineStep(
                    id="n1",
                    label="章节理解",
                    status="pending",
                    unit_keys=["n1/ch01"],
                    warning_count=0,
                    degraded_count=0,
                    stale_count=0,
                )
            ],
            units=[
                models.UnitSnapshot(
                    key="n1/ch01",
                    label="第 1 章",
                    status="pending",
                    status_label="待运行",
                    stale_reason=None,
                    degraded=False,
                    warnings=[],
                    failure=None,
                )
            ],
        ),
        "StartJobInput": models.StartJobInput(
            project_id="project_1",
            quote_id="quote_1",
            request_id="request_1",
            force=False,
        ),
        "JobSnapshot": job,
        "KeepResult": models.KeepResult(warnings=[]),
        "CostQuote": models.CostQuote(
            quote_id="quote_1",
            project_id="project_1",
            request={"action": "run"},
            scope="review1",
            calls=5,
            max_calls=15,
            expected_cost_yuan=0.1,
            max_cost_yuan=0.3,
            run_limit_yuan=10,
            lines=[
                {
                    "node": node,
                    "label": label,
                    "model": "假模型",
                    "calls": calls,
                    "max_calls": calls * 3,
                    "expected_cost_yuan": 0.02 * calls,
                    "max_cost_yuan": 0.06 * calls,
                }
                for node, label, calls in [
                    ("n1", "章节理解", 3),
                    ("n2", "设定库", 1),
                    ("n3", "分集计划", 1),
                ]
            ],
            detail="仅为合同测试虚构金额，首次报价包含 N1、N2、N3。",
            human_changes=[],
            can_start=True,
            blocked_issues=[],
        ),
        "JobStreamMessage": models.JobEventMessage(
            event=models.JobEvent(
                job_id="job_1",
                seq=2,
                type="stop_requested",
                snapshot=job,
            )
        ),
        "RemovalResult": models.RemovalResult(removed=True),
        "Review1Snapshot": read_models.Review1Snapshot(read_only=True, **review),
        "EpisodeSnapshot": read_models.AvailableEpisode(
            available=True,
            read_only=True,
            episode_id="E01",
            **episode,
        ),
        "ScriptSnapshot": shot_models.AvailableScript(
            available=True,
            character_names=episode["character_names"],
            script=store.read(script_key("E01"), StoredScript),
        ),
        "SourceSnapshot": read_models.SourceSnapshot.model_validate(source),
    }


@pytest.fixture
def assert_failed_author_operation(storage_bytes):
    """拒绝保存只能追加完整失败观察；原业务、索引和已有观察逐字节保留。"""
    from novel2storyboard.observations.reader import decode_event

    def check(root, project_id, before, *, expected=1):
        after = storage_bytes(root)
        assert {path: after.get(path) for path in before} == before
        added = after.keys() - before.keys()
        assert len(added) == expected * 2
        prefix = Path("observations/v1/projects") / project_id / "events"
        assert all(path.parent == prefix for path in added)
        events = [decode_event(after[path]) for path in added]
        started = [e for e in events if e.event_type == "author_operation_started"]
        finished = [e for e in events if e.event_type == "author_operation_finished"]
        assert len(started) == len(finished) == expected
        assert {e.operation_id for e in started} == {e.operation_id for e in finished}
        assert all(e.outcome == "failed" and e.has_content_change is None for e in finished)
        assert all(e.project_id == project_id for e in events)

    return check
