"""保存、确认和保留分镜共用行引用检查；旧作品没有行号时不补造引用。"""

from novel2storyboard.pipeline.nodes.n4_script import Script
from novel2storyboard.schema import EpisodeDocument
from novel2storyboard.schema.common import ValidationIssue


def check_line_refs(doc: EpisodeDocument, script: Script) -> list[ValidationIssue]:
    known = {line.line_id for line in script.all_lines()}
    return [
        ValidationIssue(
            "unknown_line_id",
            shot.shot_id,
            f"镜头引用了本集剧本里没有的行：{line_id}。剧本已重新生成，请重新生成本集分镜",
        )
        for scene in doc.episode.scenes
        for shot in scene.shots
        for line_id in shot.line_ids or []
        if line_id not in known
    ]
