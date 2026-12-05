/**
 * 月视图：6 行 x 7 列网格（周一起始）。
 * 每格显示当天前 3 条日程 chip，超出显示「还有 N 项」；
 * 点击格子跳转到该天的日视图；点击 chip 打开日程编辑弹窗。
 * 注：跨天日程只在开始日显示（v1 简化，后续阶段可增强）。
 */
import { useMemo } from 'react'
import type { CSSProperties } from 'react'
import { addDays, endOfDay, format, isSameMonth, startOfDay, startOfMonth, startOfWeek } from 'date-fns'
import { apiToLocal, parseDateOnly } from '../../api/datetime'
import { useUiStore } from '../../store/uiStore'
import { useEventsInRange } from './hooks'

const WEEK_HEADS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const MAX_CHIPS = 3

export function MonthView() {
  const currentDate = useUiStore((s) => s.currentDate)
  const setCurrentDate = useUiStore((s) => s.setCurrentDate)
  const setView = useUiStore((s) => s.setView)
  const openEditDialog = useUiStore((s) => s.openEditDialog)

  // anchor/cells 必须 memo：parseDateOnly 每次渲染都返回新 Date 对象，
  // 不稳定的依赖会让下游 useMemo 全部失效（React Compiler 也会告警）
  const anchor = useMemo(() => parseDateOnly(currentDate), [currentDate])
  const cells = useMemo(() => {
    const gridStart = startOfWeek(startOfMonth(anchor), { weekStartsOn: 1 })
    return Array.from({ length: 42 }, (_, i) => addDays(gridStart, i))
  }, [anchor])

  const { data: allEvents = [], isError } = useEventsInRange(startOfDay(cells[0]), endOfDay(cells[41]))

  const byDayKey = useMemo(() => {
    const map = new Map<string, typeof allEvents>()
    for (const e of allEvents) {
      const key = format(apiToLocal(e.start_at), 'yyyy-MM-dd')
      const list = map.get(key)
      if (list) list.push(e)
      else map.set(key, [e])
    }
    for (const list of map.values()) list.sort((a, b) => a.start_at.localeCompare(b.start_at))
    return map
  }, [allEvents])

  return (
    <div className="monthview">
      {isError && <div className="error-banner">无法连接后端，请先启动 API 服务（端口 8000）</div>}
      <div className="monthview-head">
        {WEEK_HEADS.map((w) => (
          <div key={w} className="monthview-head-cell">
            {w}
          </div>
        ))}
      </div>
      <div className="monthview-grid">
        {cells.map((day) => {
          const key = format(day, 'yyyy-MM-dd')
          const dayEvents = byDayKey.get(key) ?? []
          const visible = dayEvents.slice(0, MAX_CHIPS)
          const more = dayEvents.length - visible.length
          const cellClass = [
            'month-cell',
            isSameMonth(day, anchor) ? '' : 'month-cell--other',
            format(day, 'yyyy-MM-dd') === format(new Date(), 'yyyy-MM-dd') ? 'month-cell--today' : '',
          ]
            .filter(Boolean)
            .join(' ')

          return (
            <div
              key={key}
              className={cellClass}
              title="点击查看日视图"
              onClick={() => {
                setCurrentDate(day)
                setView('day')
              }}
            >
              <div className="month-cell-head">
                <span className="month-cell-num">{format(day, 'd')}</span>
                {dayEvents.length > 0 && <span className="month-cell-count">{dayEvents.length} 项</span>}
              </div>
              {visible.map((e) => (
                <button
                  key={e.id}
                  type="button"
                  className="month-chip"
                  style={{ '--chip-color': e.category?.color ?? '#64748b' } as CSSProperties}
                  onClick={(ev) => {
                    ev.stopPropagation()
                    openEditDialog(e.id)
                  }}
                >
                  <span className="dot" />
                  {format(apiToLocal(e.start_at), 'HH:mm')} {e.title}
                </button>
              ))}
              {more > 0 && <span className="month-more">还有 {more} 项…</span>}
            </div>
          )
        })}
      </div>
    </div>
  )
}
