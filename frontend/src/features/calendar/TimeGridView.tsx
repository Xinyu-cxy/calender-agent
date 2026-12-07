/**
 * 日/周视图共用的时间轴网格。
 *
 * - 24 小时纵向网格（--hour-height 可调），首次进入自动滚到早 8 点；
 * - 每天一列，列内日程用 layoutDayEvents 计算并排位置，绝对定位渲染；
 * - 点击空白时段 -> 新建日程弹窗（预填该时间）；
 * - 接收 Todo 拖拽（drop）-> 新建日程弹窗（预填 Todo 标题/分类/预估时长）；
 * - 今天的列渲染当前时间红线，每分钟刷新。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties, DragEvent as ReactDragEvent, MouseEvent as ReactMouseEvent } from 'react'
import { addMinutes, endOfDay, format, isToday, startOfDay } from 'date-fns'
import { apiToLocal, toInputValue } from '../../api/datetime'
import type { PendingChangeDTO } from '../../api/types'
import { useChanges } from '../changes/hooks'
import { describeChange, ghostRange } from '../changes/format'
import { useUiStore } from '../../store/uiStore'
import { useEventsInRange } from './hooks'
import { layoutDayEvents } from './layout'
import { EventBlock } from './EventBlock'
import { PendingChangeBlock } from './PendingChangeBlock'

export const HOUR_PX = 56
const SNAP_MINUTES = 30
const WEEKDAY_LABELS = ['周日', '周一', '周二', '周三', '周四', '周五', '周六']

interface Props {
  days: Date[] // 日视图传 1 天，周视图传 7 天
}

/** Todo 拖拽时通过 dataTransfer 携带的数据（见 TodoPanel.handleDragStart） */
interface DraggedTodo {
  id: number
  title: string
  estimate_minutes: number | null
}

export function TimeGridView({ days }: Props) {
  const openCreateDialog = useUiStore((s) => s.openCreateDialog)
  const openEditDialog = useUiStore((s) => s.openEditDialog)
  const setView = useUiStore((s) => s.setView)
  const setCurrentDate = useUiStore((s) => s.setCurrentDate)

  const rangeStart = useMemo(() => startOfDay(days[0]), [days])
  const rangeEnd = useMemo(() => endOfDay(days[days.length - 1]), [days])
  const { data: allEvents = [], isLoading, isError } = useEventsInRange(rangeStart, rangeEnd)

  const byDay = useMemo(
    () =>
      days.map((day) => {
        const ds = startOfDay(day)
        const de = endOfDay(day)
        const dayEvents = allEvents.filter(
          (e) => apiToLocal(e.start_at) < de && apiToLocal(e.end_at) > ds,
        )
        return { day, positions: layoutDayEvents(dayEvents, ds) }
      }),
    [days, allEvents],
  )

  // 待确认的 AI 变更（阶段 4/6）：
  // - event create/update -> 一个虚线预览块；series -> 每节课一个预览块（同一变更 id）
  // - event delete -> 不画预览块，在原日程块上加红色标记
  const { data: changes = [] } = useChanges()
  const pendingGhosts = useMemo(() => {
    const ghosts: { key: string; change: PendingChangeDTO; label: string; start: Date; end: Date }[] = []
    for (const c of changes) {
      if (c.status !== 'pending') continue
      if (c.entity_type === 'event') {
        if (c.operation === 'delete') continue
        const r = ghostRange(c)
        if (r) ghosts.push({ key: `pc-${c.id}`, change: c, label: describeChange(c), start: r.start, end: r.end })
      } else if (c.entity_type === 'series') {
        for (const p of c.preview_events ?? []) {
          ghosts.push({
            key: `pc-${c.id}-${p.start_at}`,
            change: c,
            label: p.title,
            start: new Date(p.start_at),
            end: new Date(p.end_at),
          })
        }
      }
    }
    return ghosts
  }, [changes])
  const pendingDeleteByEntityId = useMemo(() => {
    const map = new Map<number, PendingChangeDTO>()
    for (const c of changes) {
      if (
        c.status === 'pending' &&
        c.entity_type === 'event' &&
        c.operation === 'delete' &&
        c.entity_id != null
      ) {
        map.set(c.entity_id, c)
      }
    }
    return map
  }, [changes])

  // 当前时间红线：每分钟触发一次重渲染
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 60_000)
    return () => window.clearInterval(timer)
  }, [])
  const nowPct = ((now.getHours() * 60 + now.getMinutes()) / 1440) * 100

  // 首次挂载滚动到早 8 点附近
  const scrollRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = 8 * HOUR_PX - 60
  }, [])

  /** 由鼠标/拖拽位置换算成「距 0 点的分钟数」，按 30 分钟对齐 */
  function minutesFromClientY(clientY: number, el: HTMLElement): number {
    const rect = el.getBoundingClientRect()
    const raw = ((clientY - rect.top) / rect.height) * 24 * 60
    return Math.max(0, Math.min(24 * 60 - SNAP_MINUTES, Math.floor(raw / SNAP_MINUTES) * SNAP_MINUTES))
  }

  function handleColumnClick(day: Date, e: ReactMouseEvent<HTMLDivElement>) {
    const start = addMinutes(startOfDay(day), minutesFromClientY(e.clientY, e.currentTarget))
    openCreateDialog({
      defaultStart: toInputValue(start),
      defaultEnd: toInputValue(addMinutes(start, 60)),
    })
  }

  function handleDrop(day: Date, e: ReactDragEvent<HTMLDivElement>) {
    e.preventDefault()
    const raw = e.dataTransfer.getData('application/x-planner-todo')
    if (!raw) return
    let todo: DraggedTodo
    try {
      todo = JSON.parse(raw) as DraggedTodo
    } catch {
      return
    }
    const start = addMinutes(startOfDay(day), minutesFromClientY(e.clientY, e.currentTarget))
    const duration = todo.estimate_minutes != null && todo.estimate_minutes > 0 ? todo.estimate_minutes : 60
    // 拖入 = 打开预填好的新建弹窗，由用户确认后写入（不静默创建）
    openCreateDialog({
      defaultStart: toInputValue(start),
      defaultEnd: toInputValue(addMinutes(start, duration)),
      presetTitle: todo.title,
    })
  }

  const gridStyle = { '--day-count': days.length } as CSSProperties

  return (
    <div className="timegrid" style={gridStyle}>
      {isError && <div className="error-banner">无法连接后端，请先启动 API 服务（端口 8000）</div>}
      <div className="timegrid-scroll" ref={scrollRef}>
        <div className="timegrid-header">
          <div className="timegrid-gutter-spacer" />
          {days.map((day) => (
            <button
              key={day.toISOString()}
              type="button"
              className={`day-head${isToday(day) ? ' day-head--today' : ''}`}
              onClick={() => {
                setCurrentDate(day)
                setView('day')
              }}
              title="切换到该天的日视图"
            >
              <span className="day-head-dow">{WEEKDAY_LABELS[day.getDay()]}</span>
              <span className="day-head-dom">{format(day, 'd')}</span>
            </button>
          ))}
        </div>

        <div className="timegrid-body">
          <div className="timegrid-gutter">
            {Array.from({ length: 24 }, (_, h) => (
              <div key={h} className="hour-label">
                {h > 0 && <span>{`${String(h).padStart(2, '0')}:00`}</span>}
              </div>
            ))}
          </div>

          {byDay.map(({ day, positions }) => (
            <div
              key={day.toISOString()}
              className={`day-col${isToday(day) ? ' day-col--today' : ''}`}
              onClick={(e) => handleColumnClick(day, e)}
              onDrop={(e) => handleDrop(day, e)}
              onDragOver={(e) => e.preventDefault()}
            >
              {positions.map((p) => (
                <EventBlock
                  key={p.event.id}
                  position={p}
                  onClick={() => openEditDialog(p.event.id)}
                  pendingDelete={pendingDeleteByEntityId.get(p.event.id)}
                />
              ))}
              {pendingGhosts.map((g) => {
                const ds = startOfDay(day)
                if (g.start >= endOfDay(day) || g.end <= ds) return null
                return (
                  <PendingChangeBlock
                    key={g.key}
                    change={g.change}
                    label={g.label}
                    start={g.start}
                    end={g.end}
                    dayStart={ds}
                  />
                )
              })}
              {isToday(day) && <div className="now-line" style={{ top: `${nowPct}%` }} />}
            </div>
          ))}

          {isLoading && <div className="loading-hint">加载中…</div>}
        </div>
      </div>
    </div>
  )
}
