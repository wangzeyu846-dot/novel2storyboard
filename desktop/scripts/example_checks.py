"""校验旧运行产物并净化随包诊断。"""

import json
import re
from pathlib import Path

from pydantic import BaseModel

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.gates import review1_is_current
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n2_bible import to_story_bible
from novel2storyboard.pipeline.nodes.n4_script import Script, check_script
from novel2storyboard.pipeline.review import recheck_review1
from novel2storyboard.pipeline.staleness import CHANGED_NOTE, REMOVED_NOTE
from novel2storyboard.pipeline.store import (
    BIBLE_DRAFT,
    PLAN_DRAFT,
    SETTINGS,
    RunStore,
    Status,
    UnitState,
    board_key,
    fingerprint,
    pristine_key,
    script_key,
)
from novel2storyboard.pipeline.units import Stage2, load_understandings
from novel2storyboard.schema import EpisodeDocument, ShotStatus, validate_episode

_FINGERPRINT = re.compile(r"[a-f0-9]{64}")
_PUBLIC_WARNINGS = re.compile(
    r"这一集(?:的台词共约 [0-9]+ 字|共 [0-9]+ 个镜头|总时长约 [0-9.]+ 秒)，"
    r"偏离了目标范围 [0-9.]+～[0-9.]+ (?:字|个|秒)|"
    r"有 [0-9]+ 个镜头的时长不够念完台词，程序已补到所需秒数"
)
_PUBLIC_SHOT_ISSUES = re.compile(
    r"模型多次输出不合格，这个镜头已降级为保底镜头，需要人工处理|"
    r"说话人 C[0-9]+ 不在本镜头的出镜角色中；如果人不在画面里，"
    r"台词类型应为 off_screen（画外音）"
)
_PRIVATE_TEXT = re.compile(
    r"(?:^|[\s'\"：:(])(?:/(?:Users|home|private|var|tmp|Volumes|etc)/|[A-Za-z]:[\\/])|"
    r"(?:sk-[\w-]{16,}|Bearer\s+[\w.-]{12,}|(?:API_KEY|api_key)\s*[:=])"
)


class SourceRun(RunStore):
    def read_bytes(self, relative: str) -> bytes:
        path = self.root
        if path.is_symlink():
            raise ValueError("源运行目录不能是符号链接。")
        for part in Path(relative).parts:
            path /= part
            if path.is_symlink():
                raise ValueError("源产物不能是符号链接。")
        return path.read_bytes()

    def read_text(self, key: str) -> str:
        return self.read_bytes(f"{key}.json").decode("utf-8")

    def _load_states(self) -> dict[str, UnitState]:
        return {
            key: UnitState.model_validate(state)
            for key, state in json.loads(self.read_bytes("state.json")).items()
        }


def validated_stage2(store: RunStore, source: Source, config: PipelineConfig) -> Stage2:
    loaded, issues, _ = recheck_review1(store, source, config)
    if issues or not review1_is_current(store):
        raise ValueError("原运行的审核点 1 未通过现有校验或确认已失效。")
    stage2 = Stage2.load(store)
    points = {p.plot_point_id: p for c in load_understandings(store, source) for p in c.plot_points}
    expected_bible = to_story_bible(loaded[BIBLE_DRAFT], loaded[SETTINGS])
    # 冻结评测的旧正式设定早于 ADR-023，允许它保留没有内置路人卡的原貌。
    if all(card.character_id != "C00" for card in stage2.bible.characters):
        expected_bible.characters = [
            card for card in expected_bible.characters if card.character_id != "C00"
        ]
    if (
        stage2.plan != loaded[PLAN_DRAFT]
        or stage2.points != points
        or stage2.bible != expected_bible
        or any(not re.fullmatch(r"E[0-9]{2,}", eid) for eid in stage2.episode_ids())
    ):
        raise ValueError("正式设定、分集计划或情节点与已确认稿不一致。")
    return stage2


def _validate_board(
    doc: EpisodeDocument, script: Script, stage2: Stage2, source: Source, episode_id: str
) -> bool:
    # 降级可以保留，但编号、角色、地点、原文及剧本行引用必须仍能定位。
    if doc.episode.episode_id != episode_id or validate_episode(
        doc, stage2.bible, source.source_index()
    ):
        raise ValueError(f"{episode_id} 分镜格式或跨对象引用校验未通过。")
    scene_lines = {
        scene.scene_id: {line.line_id for line in scene.lines} for scene in script.scenes
    }
    for scene in doc.episode.scenes:
        if scene.scene_id not in scene_lines or any(
            not set(shot.line_ids or ()).issubset(scene_lines[scene.scene_id])
            for shot in scene.shots
        ):
            raise ValueError(f"{episode_id} 分镜引用了不存在的剧本场次或台词行。")
    return any(
        shot.status == ShotStatus.NEEDS_HUMAN
        for scene in doc.episode.scenes
        for shot in scene.shots
    )


def validated_episode(
    store: RunStore, stage2: Stage2, source: Source, config: PipelineConfig, episode_id: str
) -> tuple[Script, dict[str, EpisodeDocument]]:
    script = store.read(script_key(episode_id), Script)
    line_ids = [line.line_id for line in script.all_lines()]
    if (
        script.episode_id != episode_id
        or check_script(script, stage2.n4_context(config, episode_id)).issues
        or len(line_ids) != len(set(line_ids))
        or len(script.scenes) != len({scene.scene_id for scene in script.scenes})
    ):
        raise ValueError(f"{episode_id} 剧本格式或分集引用校验未通过。")
    boards = {}
    for key in (board_key(episode_id), pristine_key(episode_id)):
        doc = store.read(key, EpisodeDocument)
        if _validate_board(doc, script, stage2, source, episode_id) != store.state(key).degraded:
            raise ValueError(f"{episode_id} 分镜与降级标记不一致。")
        boards[key] = doc
    for key in (script_key(episode_id), *boards):
        state = store.state(key)
        if (
            state.status not in {Status.DONE, Status.AWAITING_REVIEW, Status.APPROVED}
            or state.stale_reason
        ):
            raise ValueError(f"{episode_id} 的剧本或分镜尚无有效完成状态。")
    return script, boards


def _sanitized_issues(issues: list[str], public: re.Pattern[str]) -> list[str]:
    kept = [issue for issue in issues if public.fullmatch(issue)]
    hidden = len(issues) - len(kept)
    if hidden:
        kept.append(f"历史诊断另有 {hidden} 条，具体内容未随示例提供。")
    return kept


def sanitized_state(state: UnitState, original: bytes, packaged: bytes) -> UnitState:
    output = state.model_copy(deep=True)
    for field in ("input_fingerprint", "written_fingerprint"):
        digest = getattr(output, field)
        # 预处理没有上游产物，旧版使用空串记录输入指纹。
        if digest and not _FINGERPRINT.fullmatch(digest):
            raise ValueError("源产物状态的指纹格式不正确。")
    if original != packaged and state.written_fingerprint == fingerprint(json.loads(original)):
        output.written_fingerprint = fingerprint(json.loads(packaged))
    output.warnings = _sanitized_issues(state.warnings, _PUBLIC_WARNINGS)
    if output.stale_reason not in {None, CHANGED_NOTE, REMOVED_NOTE}:
        output.stale_reason = "历史快照中标记为过期，具体原因未随示例提供。"
    if output.failure:
        output.failure = "历史运行记录过失败，具体诊断未随示例提供。"
    return output


def sanitized_artifact(original: bytes, model: BaseModel | None) -> bytes:
    payload = json.loads(original)
    if payload.get("issues"):
        payload["issues"] = _sanitized_issues(payload["issues"], _PUBLIC_SHOT_ISSUES)
    if isinstance(model, EpisodeDocument):
        for scene in payload["episode"]["scenes"]:
            for shot in scene["shots"]:
                if shot.get("issues"):
                    shot["issues"] = _sanitized_issues(shot["issues"], _PUBLIC_SHOT_ISSUES)
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if _PRIVATE_TEXT.search(text):
        raise ValueError("原始产物包含疑似私有路径或密钥格式，需人工核对。")
    return text.encode("utf-8")
