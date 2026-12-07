"""冲突检测与替代时段算法的单测（确定性逻辑，不经过 LLM）。"""
from datetime import datetime

from app.models import Event
from app.services.conflicts import find_conflicts, suggest_alternative_slots


def _add_event(db_session, title, start, end) -> Event:
    ev = Event(title=title, start_at=start, end_at=end)
    db_session.add(ev)
    db_session.commit()
    return ev


D = datetime  # 简写


def test_no_conflict(db_session):
    _add_event(db_session, "早课", D(2026, 12, 8, 8, 0), D(2026, 12, 8, 9, 40))
    assert find_conflicts(db_session, D(2026, 12, 8, 10, 0), D(2026, 12, 8, 11, 0)) == []


def test_touching_is_not_conflict(db_session):
    """首尾相接（17:00 结束 vs 17:00 开始）不算冲突——严格重叠口径。"""
    _add_event(db_session, "上一场", D(2026, 12, 8, 16, 0), D(2026, 12, 8, 17, 0))
    assert find_conflicts(db_session, D(2026, 12, 8, 17, 0), D(2026, 12, 8, 18, 0)) == []


def test_overlap_variants(db_session):
    """部分重叠/完全包含/完全覆盖都算冲突。"""
    a = _add_event(db_session, "A", D(2026, 12, 8, 10, 0), D(2026, 12, 8, 12, 0))
    hits = find_conflicts(db_session, D(2026, 12, 8, 11, 0), D(2026, 12, 8, 13, 0))
    assert [e.id for e in hits] == [a.id]
    hits = find_conflicts(db_session, D(2026, 12, 8, 10, 30), D(2026, 12, 8, 11, 30))
    assert [e.id for e in hits] == [a.id]
    hits = find_conflicts(db_session, D(2026, 12, 8, 9, 0), D(2026, 12, 8, 13, 0))
    assert [e.id for e in hits] == [a.id]


def test_exclude_event_id(db_session):
    """修改场景：把自己排除掉，不然永远和自己冲突。"""
    a = _add_event(db_session, "A", D(2026, 12, 8, 10, 0), D(2026, 12, 8, 12, 0))
    hits = find_conflicts(
        db_session, D(2026, 12, 8, 10, 0), D(2026, 12, 8, 12, 0), exclude_event_id=a.id
    )
    assert hits == []


def test_suggestions_sorted_by_distance(db_session):
    """期望 10-11 被占：建议按时段与期望时间的距离排序。"""
    _add_event(db_session, "早课", D(2026, 12, 8, 8, 0), D(2026, 12, 8, 12, 0))
    _add_event(db_session, "午课", D(2026, 12, 8, 14, 0), D(2026, 12, 8, 16, 0))
    slots = suggest_alternative_slots(db_session, D(2026, 12, 8, 10, 0), D(2026, 12, 8, 11, 0))
    starts = [s["start"] for s in slots]
    # 空隙：7-8、12-14、16-23。距 10:00 最近的是 12:00，其次 8 点前空隙的 7:00
    assert starts[0] == D(2026, 12, 8, 12, 0)
    wanted = D(2026, 12, 8, 11, 0) - D(2026, 12, 8, 10, 0)
    assert all(s["end"] - s["start"] == wanted for s in slots)
    assert len(slots) <= 3


def test_suggestions_respect_duration(db_session):
    """空隙放不下请求时长时不产生候选。"""
    _add_event(db_session, "上午", D(2026, 12, 8, 7, 0), D(2026, 12, 8, 12, 0))
    _add_event(db_session, "下午", D(2026, 12, 8, 13, 0), D(2026, 12, 8, 23, 0))
    # 唯一空隙 12-13 只有 1 小时，放不下 2 小时
    slots = suggest_alternative_slots(db_session, D(2026, 12, 8, 9, 0), D(2026, 12, 8, 11, 0))
    assert slots == []


def test_suggestions_merge_overlapping_busy(db_session):
    """占用区间互相重叠时要先合并，否则会把重叠缝隙误判为空闲。"""
    _add_event(db_session, "A", D(2026, 12, 8, 9, 0), D(2026, 12, 8, 11, 0))
    _add_event(db_session, "B", D(2026, 12, 8, 10, 30), D(2026, 12, 8, 12, 30))
    slots = suggest_alternative_slots(db_session, D(2026, 12, 8, 10, 0), D(2026, 12, 8, 11, 0))
    starts = [s["start"] for s in slots]
    # 合并后占用 9:00-12:30；空隙 7-9 与 12:30-23 → 最近候选 12:30 与 7:00
    assert D(2026, 12, 8, 12, 30) in starts
    assert D(2026, 12, 8, 7, 0) in starts
    assert all(s not in (D(2026, 12, 8, 11, 0),) for s in starts)  # 11:00 仍在占用中，不可选
