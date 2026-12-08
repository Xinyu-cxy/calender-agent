/**
 * 时间轴上的单个日程块。
 * 位置/宽度由布局算法给出（column/columns 决定水平分栏，topPct/heightPct 决定垂直位置）。
 *
 * 阶段 4：pendingDelete —— 当存在针对本日程的「待确认删除」时，
 * 块上加红色虚线描边 + 标题划线 + ✓/✗ 快捷按钮（AI 不能悄悄删东西）。
 */
import type { CSSProperties } from 'react'
import { format } from 'date-fns'
import { apiToLocal } from '../../api/datetime'
import type { PendingChangeDTO } from '../../api/types'
import { useAcceptChange, useIsChangeActionPending, useRejectChange } from '../changes/hooks'
import type { DayEventPosition } from './layout'

interface Props {
  position: DayEventPosition
  onClick: () => void
  /** 针对本日程的待确认删除变更（无则为 undefined） */
  pendingDelete?: PendingChangeDTO
}

export function EventBlock({ position, onClick, pendingDelete }: Props) {
  const accept = useAcceptChange()
  const reject = useRejectChange()
  const changeActionBusy = useIsChangeActionPending()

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
      className={[
        'event-block',
        compact ? 'event-block--compact' : '',
        pendingDelete ? 'event-block--pending-delete' : '',
      ]
        .filter(Boolean)
        .join(' ')}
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
          {event.location ? ` @ ${event.location}` : ''}
        </span>
      )}
      {pendingDelete && (
        <span className="pending-actions pending-actions--float" onClick={(e) => e.stopPropagation()}>
          <button
            type="button"
            className="pending-btn pending-btn--ok"
            title="确认删除该日程"
            disabled={changeActionBusy || accept.isPending || reject.isPending}
            onClick={() => accept.mutate(pendingDelete.id)}
          >
            ✓
          </button>
          <button
            type="button"
            className="pending-btn pending-btn--no"
            title="保留该日程"
            disabled={changeActionBusy || accept.isPending || reject.isPending}
            onClick={() => reject.mutate(pendingDelete.id)}
          >
            ✕
          </button>
        </span>
      )}
    </div>
  )
}
