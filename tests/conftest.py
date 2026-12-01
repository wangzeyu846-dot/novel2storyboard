"""各测试目录共用的夹具：用假模型的示例回复搭出各阶段的运行目录。

放在 tests/ 顶层，评测测试（tests/eval）和流水线测试（tests/pipeline）都要用同一套，避免复制。
"""

import json
from pathlib import Path

import pytest

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.nodes.n0_preprocess import preprocess

ROOT = Path(__file__).parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "pipeline"


@pytest.fixture(scope="session")
def config():
    return load_config(ROOT / "n2s.example.toml")


@pytest.fixture(scope="session")
def source():
    return preprocess((FIXTURES / "novel_3ch.txt").read_text(encoding="utf-8"))


@pytest.fixture
def reply_text():
    def load(name: str) -> str:
        return (FIXTURES / f"{name}_reply.json").read_text(encoding="utf-8")

    return load


@pytest.fixture
def reply_data(reply_text):
    def load(name: str) -> dict:
        return json.loads(reply_text(name))

    return load


@pytest.fixture
def understandings(source, reply_data):
    """三章的章节理解结果（由示例输出组装而来）。"""
    from novel2storyboard.pipeline.nodes.n1_understand import (
        UnderstandingDraft,
        assemble_understanding,
    )

    return [
        assemble_understanding(
            UnderstandingDraft.model_validate(reply_data(f"n1_ch{c.chapter:02d}")), c
        )
        for c in source.chapters
    ]


@pytest.fixture
def staged_store(tmp_path, source, understandings, reply_data):
    """已经跑完第一段、停在审核点 1 的运行目录。"""
    from novel2storyboard.pipeline.nodes.n2_bible import BibleReply, assemble_bible
    from novel2storyboard.pipeline.nodes.n3_plan import PlanReply, assemble_plan
    from novel2storyboard.pipeline.store import (
        BIBLE_DRAFT,
        PLAN_DRAFT,
        SETTINGS,
        SOURCE,
        RunStore,
        Status,
        chapter_key,
    )
    from novel2storyboard.schema import ProjectSettings

    store = RunStore(tmp_path / "run")
    waiting = Status.AWAITING_REVIEW
    store.write(SOURCE, source, input_fingerprint="src")
    store.write(SETTINGS, ProjectSettings(), input_fingerprint="settings")
    for understanding in understandings:
        key = chapter_key(understanding.chapter)
        store.write(key, understanding, input_fingerprint="n1", status=waiting)
    bible_draft = assemble_bible(BibleReply.model_validate(reply_data("n2")))
    store.write(BIBLE_DRAFT, bible_draft, input_fingerprint="n2", status=waiting)
    plan = assemble_plan(PlanReply.model_validate(reply_data("n3")))
    store.write(PLAN_DRAFT, plan, input_fingerprint="n3", status=waiting)
    return store


@pytest.fixture
def fresh_store(tmp_path, source):
    """刚执行完“新建作品”的运行目录：只有预处理后的原文和项目设置。"""
    from novel2storyboard.pipeline.store import SETTINGS, SOURCE, RunStore
    from novel2storyboard.schema import ProjectSettings

    store = RunStore(tmp_path / "run")
    store.write(SOURCE, source, input_fingerprint="src")
    store.write(SETTINGS, ProjectSettings(), input_fingerprint="settings")
    return store


@pytest.fixture
def full_replies(reply_text):
    """跑完整个示例小说所需的全部模型回复（假模型用）。"""

    def make() -> dict[str, list]:
        return {
            "n1": [reply_text(f"n1_ch{n:02d}") for n in (1, 2, 3)],
            "n2": [reply_text("n2")],
            "n3": [reply_text("n3")],
            "n4": [reply_text("n4_E01"), reply_text("n4_E02")],
            "n5": [reply_text("n5_E01"), reply_text("n5_E02")],
        }

    return make


@pytest.fixture
def finished(fresh_store, config, full_replies, source):
    """两段都跑完、停在各集审核点 2 的运行目录，以及用过的假模型。"""
    from novel2storyboard.pipeline.llm import FakeLLM
    from novel2storyboard.pipeline.review import confirm_review1
    from novel2storyboard.pipeline.runner import run

    llm = FakeLLM(full_replies())
    assert run(fresh_store, llm, config, approve_cost=lambda _: True).stopped_at == "review1"
    assert confirm_review1(fresh_store, source, config).ok
    assert run(fresh_store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
    return fresh_store, llm


@pytest.fixture
def edit_json():
    """模拟作者手改运行目录里的文件。"""

    def edit(store, key: str, change) -> None:
        path = store.path(key)
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    return edit


@pytest.fixture
def relabelled_draft():
    from novel2storyboard.pipeline.nodes.n2_basis import verify_basis
    from novel2storyboard.pipeline.nodes.n2_bible import Basis, BibleDraft, N2Context
    from novel2storyboard.pipeline.store import BIBLE_DRAFT

    def change_artifact(store, understandings, source, fabricated: str):
        """走生成时的真实路径：作者看到的草稿里，编造的句子已被程序把“原文”改标成“推断”。"""
        draft = store.read(BIBLE_DRAFT, BibleDraft)
        lin = next(c for c in draft.characters if c.name == "林晚")
        lin.appearance = f"{lin.appearance}，{fabricated}"
        lin.appearance_basis = Basis.FROM_TEXT
        fixed, notes = verify_basis(draft, N2Context(understandings, source))
        assert notes  # 程序确实改了标
        store.write_as_author(BIBLE_DRAFT, fixed)
        return fixed

    return change_artifact


@pytest.fixture
def make_fallback():
    from novel2storyboard.schema import PLACEHOLDER

    def change_artifact(store, edit_json, *, needs_human: bool = True):
        def change(d):
            shot = d["episode"]["scenes"][0]["shots"][0]
            shot["summary"] = shot["keyframe"] = PLACEHOLDER
            if needs_human:
                shot.update(status="needs_human", issues=["模型多次输出不合格"])

        edit_json(store, "n5/E01", change)

    return change_artifact


@pytest.fixture
def stale_line_ids():
    from novel2storyboard.pipeline.store import board_key

    def change_artifact(store, edit_json):
        def change(d):
            for scene in d["episode"]["scenes"]:
                for shot in scene["shots"]:
                    shot["line_ids"] = ["E01-L99-OLD"]

        edit_json(store, board_key("E01"), change)

    return change_artifact


@pytest.fixture
def add_absent_character():
    """给 E01 第一个镜头加一个不在对应情节点人物里的有名角色，返回他的名字。"""
    from novel2storyboard.pipeline.episode_io import load_episode
    from novel2storyboard.pipeline.nodes.n4_script import Script
    from novel2storyboard.pipeline.store import BIBLE, board_key, script_key
    from novel2storyboard.pipeline.units import Stage2
    from novel2storyboard.schema import CROWD_CHARACTER_ID, StoryBible
    from novel2storyboard.schema.episode import ShotCharacter

    def add(store, source, config) -> str:
        stage2 = Stage2.load(store)
        script = store.read(script_key("E01"), Script)
        doc = load_episode(store, board_key("E01"))
        shot = doc.episode.scenes[0].shots[0]
        lines = {line.line_id: line for line in script.all_lines()}
        names = {
            n for lid in shot.line_ids for n in stage2.points[lines[lid].plot_point_id].characters
        }
        bible = store.read(BIBLE, StoryBible)
        card = next(
            c
            for c in bible.characters
            if c.character_id != CROWD_CHARACTER_ID and not ({c.name, *c.aliases} & names)
        )
        shot.characters.append(
            ShotCharacter(character_id=card.character_id, expression="平静", pose_position="右侧")
        )
        # 作者手改文件：不经过保存入口，保持文件里的旧提示不变
        store.write_as_author(board_key("E01"), doc)
        return card.name

    return add
