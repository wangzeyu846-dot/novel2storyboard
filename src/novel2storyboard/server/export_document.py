"""从已捕获的审核视图组成显示文档，供后续 Excel/PDF 生成器复用。"""

from datetime import UTC, datetime

from novel2storyboard.pipeline.episode_io import load_episode
from novel2storyboard.pipeline.store import BIBLE, board_key
from novel2storyboard.schema import StoryBible
from novel2storyboard.schema.enums import zh_label
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.export_capture import ExportCapture
from novel2storyboard.server.export_labels import character_label, dialogue_label, markers
from novel2storyboard.server.export_models import (
    ExportDocument,
    ExportEpisode,
    ExportScene,
    ExportSelection,
    ExportShot,
)
from novel2storyboard.server.export_service import preview_capture
from novel2storyboard.server.views.episode import ShotCard


def _shot(card: ShotCard, names: dict[str, str], status: str) -> ExportShot:
    shot = card.shot
    notices = []
    if card.trace.approximate:
        notices.append("近似追溯")
    if not card.trace.paragraphs:
        notices.append("未取得原文段落")
    return ExportShot(
        label=f"镜 {shot.order:02d}",
        duration_seconds=shot.duration_sec,
        shot_size=zh_label(shot.shot_size),
        camera_angle=zh_label(shot.camera_angle),
        camera_move=zh_label(shot.camera_movement),
        beat=zh_label(shot.beat),
        image=f"{shot.summary}\n{shot.keyframe}",
        action=shot.action,
        characters=[character_label(c, names) for c in shot.characters],
        dialogue=[dialogue_label(d, names) for d in shot.dialogues],
        source_paragraphs=[
            f"第 {p.chapter} 章 · 第 {p.index} 段：{p.text}" for p in card.trace.paragraphs
        ],
        trace_notice="；".join(notices) or None,
        status_label=status,
        markers=markers(card),
    )


def build_export_document(capture: ExportCapture, selection: ExportSelection) -> ExportDocument:
    preview, views = preview_capture(capture, selection)
    if not preview.can_export:
        raise ServiceError.from_issues(409, preview.blocked_issues)
    data = capture.data
    bible = data.store.read(BIBLE, StoryBible)
    locations = {place.location_id: place.name for place in bible.locations}
    options = {option.episode_id: option for option in preview.episodes}
    episodes = []
    for eid in preview.selection.episode_ids:
        option = options[eid]
        view = views[eid]
        doc = load_episode(data.store, board_key(eid))
        scenes = [
            ExportScene(
                label=f"第 {number} 场",
                location_name=locations.get(scene.location_id),
                time_of_day_label=zh_label(scene.time_of_day),
                shots=[
                    _shot(card, view.character_names, option.status_label)
                    for card in view.shots
                    if card.scene_no == number
                ],
            )
            for number, scene in enumerate(doc.episode.scenes, 1)
        ]
        episodes.append(
            ExportEpisode(
                label=option.label,
                title=view.title,
                confirmed=option.review_state == "confirmed",
                shot_count=view.shot_count,
                total_duration_seconds=view.total_sec,
                summary_label=option.summary_label,
                status_label=option.status_label,
                warnings=list(option.warnings),
                scenes=scenes,
            )
        )
    return ExportDocument(
        project_name=data.project.name,
        exported_at=datetime.now(UTC).isoformat(),
        is_example=data.project.is_example,
        aspect_ratio=data.parameters.aspect_ratio,
        has_unconfirmed=any(not e.confirmed for e in episodes),
        warnings=preview.warnings,
        episodes=episodes,
    )
