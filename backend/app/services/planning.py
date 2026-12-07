"""学习规划：空闲扫描 + 学习块拆分排期（阶段 7 核心算法）。

设计原则仍是「算法算、模型说」：
- 模型负责：理解任务、估算总耗时（语义判断，来自 PDF 摘录与常识）；
- 本模块负责：在 deadline 前把学习块**确定性地**排进空闲时间（约束满足）。

排期规则（全部来自 UserPreference + 日历现状）：
1. 每日允许窗口 = [sleep_end, sleep_start)；首日从「现在」起、末日截止 deadline；
2. 窗口内扣除已有日程与偏好固定占用（午休等），得到空闲缺口；
3. 缺口切学习块：每块 ≤ block_max；切完剩余不足 block_min 时，
   若缺口放得下两块则对半均分，否则整段作一块（避免 120+30 这类浪费）；
4. 每日学习总量 ≤ daily_max_minutes（周末若设置 weekend_max_minutes 则用之）；
5. 总容量不足 -> feasible=False：调用方（模型）应如实告知并建议
   延长 DDL / 减少任务量 / 调整偏好，而不是硬塞。
"""
import json
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from app.db.session import local_now
from app.services import events as events_service
from app.services import preferences as preferences_service

MIN_GAP_MINUTES = 15   # 短于此的空闲不值得返回/排期
MAX_PLAN_DAYS = 180    # 规划跨度上限（天）
MAX_PLAN_BLOCKS = 100  # 单次计划的学习块数上限


def parse_hhmm(value: str) -> time:
    h, m = value.split(":")
    return time(hour=int(h), minute=int(m))


def _hhmm_on(day: date, value: str) -> datetime:
    return datetime.combine(day, parse_hhmm(value))


def _merge_busy(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for s, e in sorted(intervals):
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def _busy_in_window(db: Session, prefs, win_start: datetime, win_end: datetime):
    """窗口内的占用区间：已有日程 + 偏好固定窗口（按当天日期实例化），合并去重。"""
    busy: list[tuple[datetime, datetime]] = []
    for e in events_service.list_events(db, start=win_start, end=win_end):
        busy.append((max(e.start_at, win_start), min(e.end_at, win_end)))
    for w in json.loads(prefs.busy_windows_json or "[]"):
        try:
            ws = _hhmm_on(win_start.date(), w["start"])
            we = _hhmm_on(win_start.date(), w["end"])
        except (KeyError, ValueError, TypeError):
            continue  # 坏窗口配置跳过，不让整次规划失败
        s, e = max(ws, win_start), min(we, win_end)
        if e > s:
            busy.append((s, e))
    return _merge_busy(busy)


def _free_gaps(win_start: datetime, win_end: datetime, busy) -> list[tuple[datetime, datetime]]:
    gaps: list[tuple[datetime, datetime]] = []
    cursor = win_start
    for s, e in busy:
        if s > cursor:
            gaps.append((cursor, s))
        cursor = max(cursor, e)
    if cursor < win_end:
        gaps.append((cursor, win_end))
    return [(s, e) for s, e in gaps if (e - s) >= timedelta(minutes=MIN_GAP_MINUTES)]


def day_windows(db: Session, prefs, day: date, range_start: datetime, range_end: datetime):
    """某天在 [range_start, range_end] 边界内的空闲窗口列表（已遵守睡眠/占用偏好）。"""
    win_start = max(_hhmm_on(day, prefs.sleep_end), range_start)
    win_end = min(_hhmm_on(day, prefs.sleep_start), range_end)
    if win_start >= win_end:
        return []
    return _free_gaps(win_start, win_end, _busy_in_window(db, prefs, win_start, win_end))


def scan_free_slots(db: Session, start: datetime, end: datetime) -> list[dict]:
    """扫描时间范围内的空闲窗口（回答"我什么时候有空"/排期前置检查）。"""
    prefs = preferences_service.get_preferences(db)
    out: list[dict] = []
    day = start.date()
    last_day = min(end.date(), start.date() + timedelta(days=MAX_PLAN_DAYS))
    while day <= last_day:
        for gs, ge in day_windows(db, prefs, day, start, end):
            out.append({
                "start_at": gs.isoformat(timespec="minutes"),
                "end_at": ge.isoformat(timespec="minutes"),
                "minutes": int((ge - gs).total_seconds() // 60),
            })
        day += timedelta(days=1)
    return out


def cut_blocks(
    gap_start: datetime, gap_end: datetime, min_len: int, max_len: int
) -> list[tuple[datetime, datetime]]:
    """把一段空闲缺口切成学习块（纯函数，可单测）。"""
    out: list[tuple[datetime, datetime]] = []
    cursor = gap_start
    while len(out) < MAX_PLAN_BLOCKS:
        remaining = int((gap_end - cursor).total_seconds() // 60)
        if remaining < min_len:
            break
        take = min(max_len, remaining)
        rest = remaining - take
        if 0 < rest < min_len:
            # 剩余不够一个最小块：放得下两块则对半均分，否则整段作一块
            take = remaining // 2 if remaining >= 2 * min_len else remaining
        out.append((cursor, cursor + timedelta(minutes=take)))
        cursor = cursor + timedelta(minutes=take)
    return out


def compute_study_plan(
    db: Session, *, total_minutes: int, deadline: datetime, start_from: datetime | None = None
) -> dict:
    """为 total_minutes 分钟的任务在 deadline 前排学习块。

    返回 {feasible, planned_minutes, capacity_minutes, total_minutes, blocks:[{start_at,end_at}]}
    （不可行时可能附 error 说明）。
    """
    prefs = preferences_service.get_preferences(db)
    now = (start_from or local_now()).replace(second=0, microsecond=0)

    if deadline <= now:
        return {"feasible": False, "planned_minutes": 0, "capacity_minutes": 0,
                "total_minutes": total_minutes, "blocks": [],
                "error": "截止时间必须晚于当前时间"}
    if (deadline.date() - now.date()).days > MAX_PLAN_DAYS:
        return {"feasible": False, "planned_minutes": 0, "capacity_minutes": 0,
                "total_minutes": total_minutes, "blocks": [],
                "error": f"规划跨度超过 {MAX_PLAN_DAYS} 天，请缩短截止时间"}

    blocks: list[dict] = []
    planned = 0
    capacity = 0
    day = now.date()
    while day <= deadline.date() and planned < total_minutes and len(blocks) < MAX_PLAN_BLOCKS:
        windows = day_windows(db, prefs, day, now, deadline)
        capacity += sum(int((ge - gs).total_seconds() // 60) for gs, ge in windows)

        daily_budget = prefs.daily_max_minutes
        if prefs.weekend_max_minutes is not None and day.weekday() >= 5:
            daily_budget = prefs.weekend_max_minutes
        day_planned = 0

        for gs, ge in windows:
            if planned >= total_minutes or day_planned >= daily_budget:
                break
            for bs, be in cut_blocks(gs, ge, prefs.block_min_minutes, prefs.block_max_minutes):
                remaining_task = total_minutes - planned
                budget_left = daily_budget - day_planned
                length = min(int((be - bs).total_seconds() // 60), budget_left, remaining_task)
                if length <= 0:
                    break
                if length < prefs.block_min_minutes and length < remaining_task:
                    break  # 今日预算不够一个最小块且任务未完成 -> 今天到此为止
                blocks.append({
                    "start_at": bs.isoformat(timespec="seconds"),
                    "end_at": (bs + timedelta(minutes=length)).isoformat(timespec="seconds"),
                })
                planned += length
                day_planned += length
                if planned >= total_minutes or len(blocks) >= MAX_PLAN_BLOCKS:
                    break
            if day_planned >= daily_budget:
                break
        day += timedelta(days=1)

    return {
        "feasible": planned >= total_minutes,
        "planned_minutes": planned,
        "capacity_minutes": capacity,
        "total_minutes": total_minutes,
        "blocks": blocks,
    }
