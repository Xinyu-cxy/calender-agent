"""公共 schema 工具。"""
from datetime import datetime
from typing import Annotated

from pydantic import BeforeValidator


def _strip_tzinfo(value: datetime) -> datetime:
    """把带时区的输入剥掉 tzinfo，按「本地墙上时间」处理。

    全项目时间决策（docs/architecture.md 第 5 节）：统一存 naive datetime。
    前端与 Agent 产出的都是本地时间；对带时区后缀的输入（如 +08:00）
    直接剥离而非换算，避免库内 aware/naive 混杂导致比较报错。
    """
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.replace(tzinfo=None)
    return value


LocalDatetime = Annotated[datetime, BeforeValidator(_strip_tzinfo)]
