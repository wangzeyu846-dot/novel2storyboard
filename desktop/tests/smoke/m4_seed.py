"""仅测试预置：消费公开假回复，不创建模型客户端或网络连接。"""

import json
import socket
import sys
from pathlib import Path

from novel2storyboard.pipeline.config import load_config
from novel2storyboard.pipeline.llm import FakeLLM
from novel2storyboard.pipeline.nodes.n0_preprocess import preprocess
from novel2storyboard.pipeline.review import confirm_review1, confirm_review2
from novel2storyboard.pipeline.runner import run
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.schema import PLACEHOLDER
from novel2storyboard.server.models import AdaptationParameters
from novel2storyboard.server.projects import ProjectService


def forbidden(*_args, **_kwargs):
    raise AssertionError("免费夹具禁止任何网络连接")


def seed(root: Path):
    socket.socket.connect = forbidden
    repository = Path(__file__).resolve().parents[3]
    fixtures = repository / "tests/fixtures/pipeline"
    source_text = (fixtures / "novel_3ch.txt").read_text()
    source = preprocess(source_text)
    service = ProjectService(root, root / "n2s.toml")
    preview = service.preview(source_text)
    project = service.create(
        "M4 免费联调夹具", preview.preview_id, AdaptationParameters(aspect_ratio="16:9")
    )
    directory = root / "projects" / project.project_id
    config = load_config(directory / "n2s.toml")
    assert all(model.base_url.startswith("http://127.0.0.1:") for model in config.models.values())
    replies = {
        "n1": ["n1_ch01", "n1_ch02", "n1_ch03"],
        "n2": ["n2"],
        "n3": ["n3"],
        "n4": ["n4_E01", "n4_E02"],
        "n5": ["n5_E01", "n5_E02"],
    }
    llm = FakeLLM(
        {
            node: [(fixtures / f"{name}_reply.json").read_text() for name in names]
            for node, names in replies.items()
        }
    )
    store = RunStore(directory)
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review1"
    assert confirm_review1(store, source, config).ok
    assert run(store, llm, config, approve_cost=lambda _: True).stopped_at == "review2"
    # 旧产物缺少剧本行引用，使用既有兼容语义并免费确认，不伪造审核状态。
    first = json.loads(store.path("n5/E01").read_bytes())
    for scene in first["episode"]["scenes"]:
        for shot in scene["shots"]:
            shot["line_ids"] = None
    store.path("n5/E01").write_text(json.dumps(first, ensure_ascii=False))
    confirmed = confirm_review2(store, "E01", source, config)
    assert confirmed.ok, str(confirmed.issues)
    second = json.loads(store.path("n5/E02").read_bytes())
    shot = second["episode"]["scenes"][0]["shots"][0]
    shot.update(
        summary=PLACEHOLDER,
        keyframe=PLACEHOLDER,
        status="needs_human",
        issues=["离线夹具：保留需人工补全的镜头。"],
    )
    store.path("n5/E02").write_text(json.dumps(second, ensure_ascii=False, indent=2))
    # 确认后仅改 JSON 排版，不改变规范内容指纹；检查导出是否真的逐字节原样。
    for name in ("review1/bible.json", "n5/E01.json", "n5/E02.json"):
        path = directory / name
        path.write_bytes(
            path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n") + b" \r\n"
        )
    return {
        "projectId": project.project_id,
        "project": str(directory),
        "name": project.name,
        "fixtureReplies": len(llm.calls),
    }


if __name__ == "__main__":
    print(json.dumps(seed(Path(sys.argv[1]).resolve()), ensure_ascii=False))
