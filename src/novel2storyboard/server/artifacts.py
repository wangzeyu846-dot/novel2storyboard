"""免费保留产物仍与运行、参数更新共用作品写占用。"""

from novel2storyboard.pipeline.runner import keep_as_valid
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.models import KeepResult
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quote_context import read_context


def keep(projects: ProjectService, project_id: str, key: str) -> KeepResult:
    with projects.access.write(project_id), projects.index.lock:
        context = read_context(projects, project_id)
        if key not in context.second_keys:
            raise ServiceError(422, "invalid_artifact", "key", "请选择当前作品的剧本或分镜。")
        result = keep_as_valid(context.store, key, context.source, context.config)
        if not result.ok:
            error = ServiceError(409, "keep_rejected", "key", "产物尚未通过检查，不能保留为有效。")
            error.issues = [
                Issue(code=i.code, where=i.where, message=i.message) for i in result.issues
            ]
            raise error
        projects.on_change(project_id)
        return KeepResult(warnings=result.warnings)
