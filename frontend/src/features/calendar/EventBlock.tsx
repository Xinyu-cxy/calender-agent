/**
 * 时间轴上的单个日程块。
 * 位置/宽度由布局算法给出（column/columns 决定水平分栏，topPct/heightPct 决定垂直位置）。
 * 阶段 4 将扩展「AI 预览态」：虚线边框 + 接受/取消按钮。
 */
import type { CSSProperties } from 'react'
import { format } from 'date-fns'
import { apiToLocal } from '../../api/datetime'
import type { DayEventPosition } from './layout'

interface Props {
  position: DayEventPosition
  onClick: () => void
}

export function EventBlock({ position, onClick }: Props) {
  const { event, column, columns, topPct, heightPct } = position
  const color = event.category?.color ?? '#64748b'
  const start = apiToLocal(event.start_at)
  const end = apiToLocal(event.end_at)
  const compact = heightPct < 3.5 // 低于约 50 分钟：单行紧凑模式

  const style = {
    top: `${topPct}%`,
    height: `${heightPct}%`,
    left: `calc(${(column / columns) * 100}% + 3px)`,
    width: `calc(${100 / columns}% - 6px)`,
    '--ev-color': color,
  } as CSSProperties

  const timeRange = `${format(start, 'HH:mm')}–${format(end, 'HH:mm')}`

  return (
    <div
      className={`event-block${compact ? ' event-block--compact' : ''}`}
      style={style}
      title={`${event.title} ${timeRange}${event.location ? ` @ ${event.location}` : ''}`}
      onClick={(e) => {
        e.stopPropagation() // 避免触发列的「点击空白新建」
        onClick()
      }}
    >
      <span className="event-block-title">{event.title}</span>
      {!compact && (
        <span className="event-block-meta">
          {timeRange}
          {event.location ? ` · ${event.location}` : ''}
        </span>
      )}
    </div>
  )
}
