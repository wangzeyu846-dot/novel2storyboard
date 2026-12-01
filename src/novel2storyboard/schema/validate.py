"""跨对象校验（设计文档 5.1～5.3）：需要把分镜和角色卡、场景卡、原文放在一起比对的规则。

单个对象内部就能判断的规则（必填、选项、长度等）在数据模型里，解析时已经检查过。
这里的每条规则是一个独立的小函数，validate_episode 依次调用并合并结果。
"""

from novel2storyboard.schema.bible import Character, StoryBible
from novel2storyboard.schema.common import ValidationIssue, find_duplicates
from novel2storyboard.schema.duration import estimate_speech_seconds
from novel2storyboard.schema.enums import DialogueType
from novel2storyboard.schema.episode import Episode, EpisodeDocument, Scene, Shot

# 原文索引：章节号 → 该章的段落总数。由预处理步骤给原文段落编号后生成。
SourceIndex = dict[int, int]


def validate_episode(
    doc: EpisodeDocument, bible: StoryBible, source_index: SourceIndex
) -> list[ValidationIssue]:
    """检查一个剧集的分镜，返回问题列表；全部通过时返回空列表。"""
    episode = doc.episode
    characters = {c.character_id: c for c in bible.characters}
    location_ids = {loc.location_id for loc in bible.locations}
    max_duration = bible.settings.max_shot_duration_sec

    issues = _check_ids_and_orders(episode)
    issues += _check_source_chapters(episode, source_index)
    for scene in episode.scenes:
        issues += _check_location(scene, location_ids)
        for shot in scene.shots:
            issues += _check_characters(shot, characters)
            issues += _check_dialogues(shot, characters)
            issues += _check_source_ref(shot, episode, source_index)
            issues += _check_duration(shot, max_duration)
    return issues


def _check_ids_and_orders(episode: Episode) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    episode_id = episode.episode_id

    for scene in episode.scenes:
        if not scene.scene_id.startswith(f"{episode_id}-S"):
            message = f"场次编号 {scene.scene_id} 与所属剧集 {episode_id} 不符"
            issues.append(ValidationIssue("id_scene_mismatch", scene.scene_id, message))
        for shot in scene.shots:
            if not shot.shot_id.startswith(f"{scene.scene_id}-K"):
                message = f"镜头编号 {shot.shot_id} 与所属场次 {scene.scene_id} 不符"
                issues.append(ValidationIssue("id_scene_mismatch", shot.shot_id, message))
        for order in find_duplicates(str(shot.order) for shot in scene.shots):
            message = f"场次 {scene.scene_id} 中有多个镜头的顺序号都是 {order}"
            issues.append(ValidationIssue("duplicate_order", scene.scene_id, message))

    for scene_id in find_duplicates(scene.scene_id for scene in episode.scenes):
        issues.append(ValidationIssue("duplicate_id", scene_id, f"场次编号 {scene_id} 重复"))
    for order in find_duplicates(str(scene.order) for scene in episode.scenes):
        message = f"剧集 {episode_id} 中有多个场次的顺序号都是 {order}"
        issues.append(ValidationIssue("duplicate_order", episode_id, message))
    all_shot_ids = (shot.shot_id for scene in episode.scenes for shot in scene.shots)
    for shot_id in find_duplicates(all_shot_ids):
        issues.append(ValidationIssue("duplicate_id", shot_id, f"镜头编号 {shot_id} 重复"))
    return issues


def _check_source_chapters(episode: Episode, source_index: SourceIndex) -> list[ValidationIssue]:
    return [
        ValidationIssue(
            "source_ref_out_of_range",
            episode.episode_id,
            f"本集标注的原文章节 第 {chapter} 章 在原文中不存在",
        )
        for chapter in episode.source_chapters
        if chapter not in source_index
    ]


def _check_location(scene: Scene, location_ids: set[str]) -> list[ValidationIssue]:
    if scene.location_id in location_ids:
        return []
    message = f"场景 {scene.location_id} 不在场景卡中，只能引用已有的场景编号"
    return [ValidationIssue("unknown_location", scene.scene_id, message)]


def _check_characters(shot: Shot, characters: dict[str, Character]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for shot_character in shot.characters:
        character = characters.get(shot_character.character_id)
        if character is None:
            message = f"出镜角色 {shot_character.character_id} 不在角色卡中，只能引用已有的角色编号"
            issues.append(ValidationIssue("unknown_character", shot.shot_id, message))
            continue
        outfit_id = shot_character.outfit_id
        if outfit_id is not None and outfit_id not in {o.outfit_id for o in character.outfits}:
            message = (
                f"服饰 {outfit_id} 不是角色 {character.character_id}（{character.name}）的服饰变体；"
                "不换装时请不要填写 outfit_id"
            )
            issues.append(ValidationIssue("unknown_outfit", shot.shot_id, message))
    return issues


def _check_dialogues(shot: Shot, characters: dict[str, Character]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    on_screen = {c.character_id for c in shot.characters}
    for dialogue in shot.dialogues:
        speaker_id = dialogue.speaker_id
        if speaker_id is None:  # 旁白没有说话人
            continue
        if speaker_id not in characters:
            message = f"台词的说话人 {speaker_id} 不在角色卡中，只能引用已有的角色编号"
            issues.append(ValidationIssue("unknown_speaker", shot.shot_id, message))
            continue  # 编号本身就是错的，再提示“改成画外音”会把模型引向错误的修法
        if dialogue.type == DialogueType.DIALOGUE and speaker_id not in on_screen:
            message = (
                f"说话人 {speaker_id} 不在本镜头的出镜角色中；"
                "如果人不在画面里，台词类型应为 off_screen（画外音）"
            )
            issues.append(ValidationIssue("speaker_not_on_screen", shot.shot_id, message))
    return issues


def _check_source_ref(
    shot: Shot, episode: Episode, source_index: SourceIndex
) -> list[ValidationIssue]:
    chapter = shot.source_ref.chapter
    end = shot.source_ref.paragraphs[1]
    if chapter not in episode.source_chapters:
        # 章节号写错时，段落号往往仍在范围内；不拦住的话，审核对照的原文和降级附带的原文片段都是错的
        covered = "、".join(f"第 {c} 章" for c in episode.source_chapters)
        message = f"原文出处指向第 {chapter} 章，但本集只改编 {covered}"
        return [ValidationIssue("source_ref_not_in_episode", shot.shot_id, message)]
    paragraph_count = source_index.get(chapter)
    if paragraph_count is None:
        message = f"原文出处指向的 第 {chapter} 章 在原文中不存在"
    elif end > paragraph_count:
        message = f"原文出处指向第 {chapter} 章第 {end} 段，但该章只有 {paragraph_count} 段"
    else:
        return []
    return [ValidationIssue("source_ref_out_of_range", shot.shot_id, message)]


def _check_duration(shot: Shot, max_duration: float) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    if shot.duration_sec > max_duration:
        message = (
            f"时长 {shot.duration_sec:g} 秒超过单镜头上限 {max_duration:g} 秒，建议拆分成多个镜头"
        )
        issues.append(ValidationIssue("duration_exceeds_max", shot.shot_id, message))
    speech_seconds = estimate_speech_seconds(shot.dialogues)
    if speech_seconds > shot.duration_sec:
        message = (
            f"念完台词约需 {speech_seconds:g} 秒，超过了镜头时长 {shot.duration_sec:g} 秒；"
            "请加长时长，或把台词拆到多个镜头"
        )
        issues.append(ValidationIssue("speech_exceeds_duration", shot.shot_id, message))
    return issues
