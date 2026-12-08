"""重复日程（课表）展开算法：每周模式 + 学期起止 -> 具体日程实例列表。

设计原则「算法算、模型说」：日期展开是确定性计算，绝不交给 LLM 逐条生成
（一学期上百节课，模型逐条产出又慢又贵又容易错）。

单双周口径：周序号从 term_start 当天起每 7 天 +1（第 1 周为单周）；
term_start 应为学期第一周的周一（模型在澄清时负责确认这一点）。

本函数是纯函数（输入 dict 输出 dict），前后端预览共用同一份实现：
后端在 _change_to_read 里实时展开生成 preview_events，前端只渲染不重算。
"""
from datetime import date, datetime, time, timedelta


def expand_patterns(
    term_start: date,
    term_end: date,
    patterns: list[dict],
    exclude_dates: set[date] | None = None,
    category_id: int | None = None,
) -> list[dict]:
    """展开为实例列表：[{title, weekday, start_at, end_at, location, weeks_parity, notes}]

    exclude_dates：整天跳过的具体日期集合（单日停课/放假，如运动会当天）。
    分工遵循混合规划铁律：哪天停课由模型做语义判断（从校历/图片识别），
    跳过动作由本算法确定性执行——排除必须在提议当轮完成，不留「事后手动删」。
    """
    out: list[dict] = []
    if term_end < term_start:
        return out
    day = term_start
    while day <= term_end:
        if exclude_dates and day in exclude_dates:
            day += timedelta(days=1)
            continue
        week_no = (day - term_start).days // 7 + 1
        iso_weekday = day.isoweekday()  # 1=周一 ... 7=周日
        for p in patterns:
            if p.get("weekday") != iso_weekday:
                continue
            parity = p.get("weeks_parity") or "all"
            if parity == "odd" and week_no % 2 == 0:
                continue
            if parity == "even" and week_no % 2 == 1:
                continue
            start_t = _parse_hhmm(p.get("start_time"))
            end_t = _parse_hhmm(p.get("end_time"))
            if start_t is None or end_t is None:
                continue
            start_dt = datetime.combine(day, start_t)
            end_dt = datetime.combine(day, end_t)
            if end_dt <= start_dt:  # 跨午夜等非法模式跳过（校验层已挡大部分）
                continue
            out.append({
                "title": p.get("title") or "(未命名)",
                "weekday": iso_weekday,
                "start_at": start_dt,
                "end_at": end_dt,
                "location": p.get("location") or "",
                "category_id": category_id,
                "weeks_parity": parity,
                "notes": p.get("notes") or "",
            })
        day += timedelta(days=1)
    return out


def _parse_hhmm(value) -> time | None:
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) < 2:
        return None
    try:
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except ValueError:
        return None
