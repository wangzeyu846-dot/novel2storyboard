import typing

import pytest
from pydantic import BaseModel

from novel2storyboard.pipeline.repair import load_prompt


def _field_names(model_cls: type[BaseModel], seen: set[type] | None = None) -> set[str]:
    seen = seen if seen is not None else set()
    if model_cls in seen:
        return set()
    seen.add(model_cls)
    names: set[str] = set()
    for name, field in model_cls.model_fields.items():
        names.add(name)
        stack = [field.annotation]
        while stack:
            annotation = stack.pop()
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                names |= _field_names(annotation, seen)
            stack.extend(typing.get_args(annotation))
    return names


@pytest.fixture
def assert_prompt_covers():
    """检查节点的 Prompt 提到了草稿数据模型（含嵌套）的每一个字段名。"""

    def check(node: str, draft_model: type[BaseModel]) -> None:
        version, body = load_prompt(node)
        assert version >= 1
        missing = sorted(name for name in _field_names(draft_model) if name not in body)
        assert not missing, f"{node}.md 没有提到这些字段：{missing}"

    return check


@pytest.fixture
def plot_points(understandings):
    return [point for u in understandings for point in u.plot_points]


@pytest.fixture
def points_by_id(plot_points):
    return {p.plot_point_id: p for p in plot_points}


@pytest.fixture
def bible(reply_data):
    from novel2storyboard.pipeline.nodes.n2_bible import BibleReply, assemble_bible, to_story_bible
    from novel2storyboard.schema import ProjectSettings

    draft = assemble_bible(BibleReply.model_validate(reply_data("n2")))
    return to_story_bible(draft, ProjectSettings())


@pytest.fixture
def plan(reply_data):
    from novel2storyboard.pipeline.nodes.n3_plan import PlanReply, assemble_plan

    return assemble_plan(PlanReply.model_validate(reply_data("n3")))


@pytest.fixture
def n4_context(plan, bible, config):
    from novel2storyboard.pipeline.nodes.n4_script import N4Context, max_line_chars

    def make(episode_id: str = "E01"):
        index = [e.episode_id for e in plan.episodes].index(episode_id)
        return N4Context(
            outline=plan.episodes[index],
            previous=plan.episodes[index - 1] if index else None,
            plan=plan,
            bible=bible,
            max_line_chars=max_line_chars(config, bible),
            targets=config.targets,
        )

    return make


@pytest.fixture
def scripts(reply_data):
    from novel2storyboard.pipeline.nodes.n4_script import ScriptReply, assemble_script

    return {
        eid: assemble_script(ScriptReply.model_validate(reply_data(f"n4_{eid}")), eid)
        for eid in ("E01", "E02")
    }


@pytest.fixture
def n5_context(scripts, plan, points_by_id, bible, source, config):
    from novel2storyboard.pipeline.nodes.n6_assemble import N5Context

    def make(episode_id: str = "E01"):
        return N5Context(
            script=scripts[episode_id],
            outline=plan.episode(episode_id),
            plot_points=points_by_id,
            bible=bible,
            source=source,
            targets=config.targets,
        )

    return make


def _key_helpers():
    from novel2storyboard.pipeline import store

    return store
