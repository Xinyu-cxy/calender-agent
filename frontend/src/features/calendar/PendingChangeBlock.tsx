/**
 * 日历上的虚线预览块：pending 变更（create/update）在时间轴上的浮层渲染。
 *
 * 设计说明：
 * - 预览块**不参与**重叠布局算法（layout.ts），它是覆盖层（更高 z-index、横向占满列），
 *   因为它是"尚未存在的日程"，不该把真实日程挤开——这正是需求说的半透明/虚线预览态；
 * - 块上内嵌 ✓/✗ 快捷确认按钮（主入口在侧边栏变更卡片，两处共用 mutations）；
 * - delete 类变更不画预览块，而是在原日程块上加红色"待删除"标记（见 EventBlock）。
 */
import type { CSSProperties } from 'react'
import type { PendingChangeDTO } from '../../api/types'
import { useAcceptChange, useRejectChange } from '../changes/hooks'
import { describeChange, diffLines, ghostRange } from '../changes/format'

interface Props {
  change: PendingChangeDTO
  dayStart: Date
}

export function PendingChangeBlock({ change, dayStart }: Props) {
  const accept = useAcceptChange()
  const reject = useRejectChange()

  const range = ghostRange(change)
  if (!range) return null

  // 换算成"距当日 0 点的分钟数"并裁剪到当天（与 layout.ts 同一套定位口径）
  const dayStartMs = dayStart.getTime()
  const startMin = Math.max(0, Math.floor((range.start.getTime() - dayStartMs) / 60_000))
  const endMin = Math.min(1440, Math.ceil((range.end.getTime() - dayStartMs) / 60_000))
  if (endMin <= startMin) return null

  const style = {
    top: `${(startMin / 1440) * 100}%`,
    height: `${((endMin - startMin) / 1440) * 100}%`,
  } as CSSProperties

  const lines = diffLines(change)
  const firstLine = lines[0]
  const busy = accept.isPending || reject.isPending

  return (
    <div className="pending-block" style={style} onClick={(e) => e.stopPropagation()}>
      <div className="pending-block-head">
        <span className="pending-block-title">{describeChange(change)}</span>
        <span className="pending-actions">
          <button
            type="button"
            className="pending-btn pending-btn--ok"
            title="接受该变更"
            disabled={busy}
            onClick={() => accept.mutate(change.id)}
          >
            ✓
          </button>
          <button
            type="button"
            className="pending-btn pending-btn--no"
            title="拒绝该变更"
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
