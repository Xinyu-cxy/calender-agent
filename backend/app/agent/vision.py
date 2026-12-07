"""图片 -> 结构化日程提取（阶段 6 多模态）。

分工（遵守「LLM SDK 只在 llm.py」铁律）：
- llm.call_vision 负责 SDK 调用；
- 本模块负责提取提示词、结果解析与校验（Pydantic）——视觉模型的输出
  和工具参数一样是**不可信输入**，必须解析校验后才能进入业务流程。

支持的图片类型（image_type）：
- timetable：周课表（weekday + 节次时间，配合学期起止展开成整学期日程）
- notice：会议/活动通知（具体日期时间 -> 单次日程）
- chat / poster / other：聊天截图、海报等，尽量提取时间地点主题
"""
import base64
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.agent import llm

EXTRACTION_PROMPT = """你是日程信息提取引擎。请观察图片，提取其中所有日程/活动/课程信息，\
只输出一个严格的 JSON 对象（不要 markdown 代码块、不要任何解释文字）。

JSON 格式：
{
  "image_type": "timetable | notice | chat | poster | other",
  "events": [
    {
      "title": "名称/主题",
      "date": "YYYY-MM-DD 或 null",
      "weekday": 1到7的整数或null,
      "start_time": "HH:MM 或 null",
      "end_time": "HH:MM 或 null",
      "location": "地点，没有则空字符串",
      "weeks_parity": "all | odd | even",
      "notes": "老师/节次等附加信息，没有则空字符串"
    }
  ],
  "term_hint": {"start_date": "YYYY-MM-DD 或 null", "end_date": "YYYY-MM-DD 或 null"},
  "uncertain": ["图中看不清或不确定的信息"]
}

规则：
1. image_type 判断：timetable=按星期几排列的周课表；notice=会议/活动通知（有具体日期）；\
chat=聊天记录截图；poster=海报；other=其他。
2. weekday 用 1-7 表示周一到周日；周课表每门课输出一条（weeks_parity：全周=all、\
单周=odd、双周=even，图中标注了才填 odd/even，否则 all）。
3. 时间用 24 小时制 HH:MM；通知类给具体 date；课表类 date 为 null、给 weekday。
4. 只提取图中真实可见的信息，禁止编造；结束时间无法确定时填 null；\
看不清的内容写进 uncertain 数组。
5. term_hint：图中若标注了学期/日期范围则填写，否则两项都为 null。"""


class VisionEvent(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: str | None = None
    weekday: int | None = Field(default=None, ge=1, le=7)
    start_time: str | None = None
    end_time: str | None = None
    location: str | None = None
    weeks_parity: Literal["all", "odd", "even"] = "all"
    notes: str | None = None


class TermHint(BaseModel):
    start_date: str | None = None
    end_date: str | None = None


class VisionExtraction(BaseModel):
    image_type: Literal["timetable", "notice", "chat", "poster", "other"] = "other"
    events: list[VisionEvent] = []
    term_hint: TermHint | None = None
    uncertain: list[str] = []


def extract_schedule(image_path: str | Path, content_type: str) -> dict:
    """读取图片文件 -> 调视觉模型 -> 解析校验为结构化 dict（失败返回 {"error": ...}）。"""
    data = Path(image_path).read_bytes()
    b64 = base64.b64encode(data).decode()
    raw = llm.call_vision(b64, content_type, EXTRACTION_PROMPT)
    return parse_extraction(raw)


def parse_extraction(raw: str) -> dict:
    """解析视觉模型输出：容忍 markdown 代码块、前后缀说明文字，Pydantic 严格校验。"""
    text = (raw or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        if start < 0:
            return {"error": "识别结果中没有 JSON", "raw": raw[:300]}
        text = text[start:]
    try:
        data, _ = json.JSONDecoder().raw_decode(text)  # 容忍 JSON 后面跟着多余文字
        return VisionExtraction.model_validate(data).model_dump()
    except (json.JSONDecodeError, ValidationError) as exc:
        return {"error": f"识别结果解析失败：{exc}", "raw": raw[:300]}
