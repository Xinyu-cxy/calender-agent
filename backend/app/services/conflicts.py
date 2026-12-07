"""冲突检测与替代时段建议（阶段 5）。

只读服务，两类调用方：
- check_time_conflicts 工具：模型在写入前主动检查；
- propose_event_changes：提议结果附带冲突信息（模型跳过检查时的兜底）。

口径说明：冲突 = 严格时间重叠（start < other_end 且 end > other_start），
首尾相接（前一场 17:00 结束、后一场 17:00 开始）不算冲突。
注意与范围查询（events_service.list_events，闭区间交集）口径不同，勿混用。
"""
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Event

# 替代时段搜索窗口（当天 07:00 - 23:00）与最多建议数
SEARCH_START_HOUR = 7
SEARCH_END_HOUR = 23
MAX_SUGGESTIONS = 3


def find_conflicts(
    db: Session, start: datetime, end: datetime, exclude_event_id: int | None = None
) -> list[Event]:
    """返回与 [start, end) 严格重叠的日程，按开始时间排序；可排除指定 id（修改场景排自己）。"""
    stmt = select(Event).where(Event.start_at < end, Event.end_at > start)
    if exclude_event_id is not None:
        stmt = stmt.where(Event.id != exclude_event_id)
    return list(db.scalars(stmt.order_by(Event.start_at)))


def suggest_alternative_slots(
    db: Session,
    start: datetime,
    end: datetime,
    exclude_event_id: int | None = None,
    limit: int = MAX_SUGGESTIONS,
) -> list[dict]:
    """在目标当天的搜索窗口内，找与期望时间最近的空闲时段（时长不变）。

    算法（确定性，不依赖 LLM）：
    1. 取当天窗口内全部占用区间，裁剪到窗口后排序、合并重叠；
    2. 扫描出所有空隙，过滤掉放不下时长的；
    3. 每个空隙产生两个候选：空隙起点、空隙内距期望开始时间最近的位置；
    4. 按「与期望开始时间的距离」排序，取前 limit 个。
    """
    duration = end - start
    day_start = start.replace(hour=SEARCH_START_HOUR, minute=0, second=0, microsecond=0)
    day_end = start.replace(hour=SEARCH_END_HOUR, minute=0, second=0, microsecond=0)
    if duration <= timedelta(0) or duration > day_end - day_start:
        return []

    busy = find_conflicts(db, day_start, day_end, exclude_event_id=exclude_event_id)
    intervals = sorted((max(e.start_at, day_start), min(e.end_at, day_end)) for e in busy)

    merged: list[tuple[datetime, datetime]] = []
    for s, e in intervals:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))

    gaps: list[tuple[datetime, datetime]] = []
    cursor = day_start
    for s, e in merged:
        if s > cursor:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < day_end:
        gaps.append((cursor, day_end))

    candidates: set[datetime] = set()
    for gap_start, gap_end in gaps:
        if gap_end - gap_start < duration:
            continue
        latest_start = gap_end - duration
        candidates.add(gap_start)
        # 空隙内距期望开始时间最近的可放位置（clamp 到 [gap_start, latest_start]）
        candidates.add(min(max(start, gap_start), latest_start))

    ordered = sorted(candidates, key=lambda c: (abs(c - start), c))
    return [{"start": c, "end": c + duration} for c in ordered[:limit]]
