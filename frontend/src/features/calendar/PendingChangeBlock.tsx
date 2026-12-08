/**
 * 日历上的虚线预览块：pending 变更在时间轴上的浮层渲染。
 *
 * 设计说明：
 * - 预览块**不参与**重叠布局算法（layout.ts），它是覆盖层（更高 z-index、横向占满列），
 *   因为它是"尚未存在的日程"，不该把真实日程挤开——正是需求说的半透明/虚线预览态；
 * - 单条变更（event create/update）与课表批量（series 的 preview_events）共用本组件，
 *   定位区间由调用方算好传入；一个 series 变更对应多个预览块，✓/✗ 都作用于整个变更；
 * - delete 类变更不画预览块，而是在原日程块上加红色"待删除"标记（见 EventBlock）。
 */
import type { CSSProperties } from 'react'
import type { PendingChangeDTO } from '../../api/types'
import { useAcceptChange, useIsChangeActionPending, useRejectChange } from '../changes/hooks'
import { diffLines } from '../changes/format'

interface Props {
  change: PendingChangeDTO
  /** 预览块标题（单条变更=describeChange；课表实例=课程名） */
  label: string
  start: Date
  end: Date
  dayStart: Date
}

export function PendingChangeBlock({ change, label, start, end, dayStart }: Props) {
  const accept = useAcceptChange()
  const reject = useRejectChange()
  const changeActionBusy = useIsChangeActionPending()

  // 换算成"距当日 0 点的分钟数"并裁剪到当天（与 layout.ts 同一套定位口径）
  const dayStartMs = dayStart.getTime()
  const startMin = Math.max(0, Math.floor((start.getTime() - dayStartMs) / 60_000))
  const endMin = Math.min(1440, Math.ceil((end.getTime() - dayStartMs) / 60_000))
  if (endMin <= startMin) return null

  const style = {
    top: `${(startMin / 1440) * 100}%`,
    height: `${((endMin - startMin) / 1440) * 100}%`,
  } as CSSProperties

  const lines = change.entity_type === 'event' ? diffLines(change) : []
  const firstLine = lines[0]
  const busy = changeActionBusy || accept.isPending || reject.isPending
  const isSeries = change.entity_type === 'series'

  return (
    <div
      className={`pending-block${isSeries ? ' pending-block--series' : ''}`}
      style={style}
      onClick={(e) => e.stopPropagation()}
    >
      <div className="pending-block-head">
        <span className="pending-block-title">{isSeries ? `📚 ${label}` : label}</span>
        <span className="pending-actions">
          <button
            type="button"
            className="pending-btn pending-btn--ok"
            title={isSeries ? '接受整份课表' : '接受该变更'}
            disabled={busy}
            onClick={() => accept.mutate(change.id)}
          >
            ✓
          </button>
          <button
            type="button"
            className="pending-btn pending-btn--no"
            title={isSeries ? '拒绝整份课表' : '拒绝该变更'}
            disabled={busy}
            onClick={() => reject.mutate(change.id)}
          >
            ✕
          </button>
        </span>
      </div>
      {firstLine && (
        <div className="pending-block-diff">
          {firstLine.label}
          {firstLine.before ? ` ${firstLine.before} → ` : '：'}
          {firstLine.after}
        </div>
      )}
    </div>
  )
}
