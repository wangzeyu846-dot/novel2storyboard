"""命令行与桌面共用的新建作品落盘，不创建模型客户端。"""

from novel2storyboard.pipeline.nodes.n0_preprocess import Source
from novel2storyboard.pipeline.store import SETTINGS, SOURCE, ArtifactError, RunStore
from novel2storyboard.schema import ProjectSettings


def initialize_project(store: RunStore, source: Source, settings: ProjectSettings) -> None:
    if store.exists(SOURCE):
        raise ArtifactError("运行目录里已经存在一个作品，请换一个目录")
    store.write(SOURCE, source, input_fingerprint="")
    store.write(SETTINGS, settings, input_fingerprint="")
