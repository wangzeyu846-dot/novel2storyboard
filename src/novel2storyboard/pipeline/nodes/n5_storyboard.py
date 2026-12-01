"""N5 分镜拆解：把一集的剧本拆成镜头草稿（设计文档 6.6）。

镜头草稿只写“怎么拍”：景别、机位、运镜、画面、动作、出镜角色。台词不让模型写——
镜头只引用剧本行的编号，台词文字由程序从剧本复制，所以分镜阶段改不了也漏不掉台词。
本文件包含草稿数据模型、解析，以及“剧本行引用关系”的检查。
"""

import json
import re
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from novel2storyboard.pipeline.config import EpisodeTargets
from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.nodes.n1_understand import PlotPoint
from novel2storyboard.pipeline.nodes.n3_plan import EpisodeOutline
from novel2storyboard.pipeline.nodes.n4_script import LineType, Script
from novel2storyboard.schema import (
    Beat,
    CameraAngle,
    CameraMovement,
    ShotCharacter,
    ShotSize,
    StoryBible,
    parse_json_as,
)
from novel2storyboard.schema.common import NonEmptyStr, StrictModel, ValidationIssue
from novel2storyboard.schema.episode import ShotSummary
from novel2storyboard.schema.parse import strip_code_fence


class ShotDraft(StrictModel):
    """模型输出的一个镜头。没有编号、顺序、台词、原文出处、状态——这些都由程序补。"""

    line_ids: list[NonEmptyStr] = Field(min_length=1)
    beat: Beat
    summary: ShotSummary
    shot_size: ShotSize
    camera_angle: CameraAngle
    camera_movement: CameraMovement
    keyframe: NonEmptyStr
    action: NonEmptyStr
    duration_sec: float = Field(ge=1, allow_inf_nan=False)
    characters: list[ShotCharacter]


class SceneShotsDraft(StrictModel):
    scene_id: NonEmptyStr
    shots: list[ShotDraft] = Field(min_length=1)


class StoryboardReply(StrictModel):
    scenes: list[SceneShotsDraft] = Field(min_length=1)


@dataclass
class N5Context:
    script: Script
    outline: EpisodeOutline
    plot_points: dict[str, PlotPoint]
    bible: StoryBible
    source: Source
    targets: EpisodeTargets


_DRAFT_PATH = re.compile(r"scenes\[(\d+)\](?:\.shots\[(\d+)\])?(?:\.(.+))?")


def position(scene_index: int, shot_index: int | None = None, field: str | None = None) -> str:
    """把草稿里的位置写成模型和作者都看得懂的话，比如“第 1 场第 2 个镜头的 shot_size”。"""
    text = f"第 {scene_index + 1} 场"
    if shot_index is not None:
        text += f"第 {shot_index + 1} 个镜头"
    return f"{text}的 {field}" if field else text


def humanize_where(where: str) -> str:
    match = _DRAFT_PATH.fullmatch(where)
    if match is None:
        return where
    shot_index = int(match[2]) if match[2] is not None else None
    return position(int(match[1]), shot_index, match[3])


def parse_storyboard_reply(text: str) -> tuple[StoryboardReply | None, list[ValidationIssue]]:
    reply, issues = parse_json_as(StoryboardReply, text)
    return reply, [ValidationIssue(i.code, humanize_where(i.where), i.message) for i in issues]


@dataclass
class LenientShot:
    scene_id: str
    index: int  # 在所属场次里的下标
    line_ids: list[str] | None  # 读不出来时为 None
    draft: ShotDraft | None  # 这个镜头本身不合格时为 None
    problems: list[str]  # 这个镜头不合格的原因


def parse_shots_leniently(text: str) -> tuple[list[LenientShot], bool]:
    """降级时用：逐个镜头解析，一个镜头填错不连累其他镜头。

    返回 (镜头列表, 结构是否可用)。连“有哪些场次、每场有哪些镜头”都读不出来时，结构不可用。
    """
    try:
        data = json.loads(strip_code_fence(text))
    except (ValueError, RecursionError):
        return [], False
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list) or not scenes:
        return [], False
    items: list[LenientShot] = []
    for scene in scenes:
        scene_id = scene.get("scene_id") if isinstance(scene, dict) else None
        shots = scene.get("shots") if isinstance(scene, dict) else None
        if not isinstance(scene_id, str) or not isinstance(shots, list):
            return [], False
        for index, raw in enumerate(shots):
            draft, problems = _read_draft(raw)
            items.append(LenientShot(scene_id, index, _read_line_ids(raw), draft, problems))
    return items, True


def _read_line_ids(raw: Any) -> list[str] | None:
    line_ids = raw.get("line_ids") if isinstance(raw, dict) else None
    if isinstance(line_ids, list) and line_ids and all(isinstance(i, str) for i in line_ids):
        return line_ids
    return None


def _read_draft(raw: Any) -> tuple[ShotDraft | None, list[str]]:
    draft, issues = parse_json_as(ShotDraft, json.dumps(raw, ensure_ascii=False))
    return draft, [f"{issue.where or '整体'}：{issue.message}" for issue in issues]


def check_coverage(reply: StoryboardReply, script: Script) -> list[ValidationIssue]:
    """检查镜头对剧本行的引用关系（设计文档 6.7 的“草稿层”）。"""
    scenes = [(s.scene_id, [shot.line_ids for shot in s.shots]) for s in reply.scenes]
    return coverage_issues(scenes, script)


def coverage_issues(
    scenes: list[tuple[str, list[list[str]]]], script: Script
) -> list[ValidationIssue]:
    """引用关系一旦出错，就无法保证“每句台词恰好出现一次”，所以这些问题都要求整体修正。"""
    expected = [s.scene_id for s in script.scenes]
    if [scene_id for scene_id, _ in scenes] != expected:
        message = f"场次必须和剧本一一对应、顺序相同，应为：{'、'.join(expected)}"
        return [ValidationIssue("scene_mismatch", "", message)]

    issues: list[ValidationIssue] = []
    all_line_ids = {line.line_id for line in script.all_lines()}
    for s, (script_scene, (_, shots)) in enumerate(zip(script.scenes, scenes, strict=True)):
        index_of = {line.line_id: i for i, line in enumerate(script_scene.lines)}
        used = dict.fromkeys(index_of, 0)
        previous_first = 0
        for k, line_ids in enumerate(shots):
            where = position(s, k, "line_ids")
            for line_id in line_ids:
                if line_id not in all_line_ids:
                    issues.append(
                        ValidationIssue("unknown_line", where, f"剧本里没有 {line_id} 这一行")
                    )
                elif line_id not in index_of:
                    message = f"{line_id} 属于别的场次，镜头只能引用本场次的剧本行"
                    issues.append(ValidationIssue("line_from_other_scene", where, message))
                else:
                    used[line_id] += 1
            if any(line_id not in index_of for line_id in line_ids):
                continue
            positions = [index_of[line_id] for line_id in line_ids]
            if positions != list(range(positions[0], positions[0] + len(positions))):
                message = "同一个镜头引用的剧本行必须是连续的几行，并按剧本顺序排列"
                issues.append(ValidationIssue("lines_not_contiguous", where, message))
            if positions[0] < previous_first:
                message = "镜头要按剧本的先后顺序排列，这个镜头对应的内容比上一个镜头还靠前"
                issues.append(ValidationIssue("shots_out_of_order", position(s, k), message))
            previous_first = positions[0]
        for line in script_scene.lines:
            if used[line.line_id] == 0:
                message = f"剧本行 {line.line_id}（{line.text[:15]}）没有被任何镜头引用"
                issues.append(ValidationIssue("line_not_covered", position(s), message))
            elif used[line.line_id] > 1 and line.type != LineType.ACTION:
                message = f"台词 {line.line_id} 被 {used[line.line_id]} 个镜头引用了，每句台词只能出现在一个镜头里"
                issues.append(ValidationIssue("line_covered_twice", position(s), message))
    return issues


def n5_input(ctx: N5Context) -> dict[str, Any]:
    """这个节点实际读入的内容。注意：不给角色外貌，镜头里不写外貌。"""
    location_names = {loc.location_id: loc.name for loc in ctx.bible.locations}
    line_fields = {"line_id", "type", "speaker_id", "text", "emotion"}
    return {
        "episode": {"title": ctx.outline.title, "synopsis": ctx.outline.synopsis},
        "scenes": [
            {
                "scene_id": scene.scene_id,
                "location": location_names.get(scene.location_id, scene.location_id),
                "time_of_day": scene.time_of_day.value,
                "weather_lighting": scene.weather_lighting,
                "summary": scene.summary,
                "lines": [
                    line.model_dump(mode="json", include=line_fields) for line in scene.lines
                ],
            }
            for scene in ctx.script.scenes
        ],
        "characters": [
            {
                "character_id": c.character_id,
                "name": c.name,
                "outfits": [o.model_dump() for o in c.outfits],
            }
            for c in ctx.bible.characters
        ],
        "settings": {
            "aspect_ratio": ctx.bible.settings.aspect_ratio.value,
            "max_shot_duration_sec": ctx.bible.settings.max_shot_duration_sec,
        },
        "targets": {
            "shots": list(ctx.targets.shots),
            "duration_sec": list(ctx.targets.duration_sec),
        },
    }
