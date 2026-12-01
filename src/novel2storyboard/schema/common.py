"""各数据模型共用的基础定义。"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

# 当前的格式版本。分镜文件和设定库文件的顶层都要写上它，以后格式升级时才知道文件是哪一版。
# 升级版本时，除了改这里，还要改各模型里 schema_version 字段允许的取值。
SCHEMA_VERSION = "0.1"

# 必填文本：去掉首尾空格后不能为空
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@dataclass(frozen=True)
class ValidationIssue:
    """一条校验问题。"""

    code: str  # 问题类型，供程序判断
    where: str  # 出问题的位置：字段路径、镜头编号等
    message: str  # 中文说明，供模型和作者阅读


class StrictModel(BaseModel):
    """所有分镜数据模型的基类：拒绝未定义的字段，防止大模型自己编造字段。"""

    model_config = ConfigDict(extra="forbid")


def find_duplicates(values: Iterable[str]) -> list[str]:
    """返回出现超过一次的值，按首次重复出现的顺序排列。"""
    seen: set[str] = set()
    duplicates: list[str] = []
    for value in values:
        if value in seen and value not in duplicates:
            duplicates.append(value)
        seen.add(value)
    return duplicates
