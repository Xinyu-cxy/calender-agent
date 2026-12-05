/**
 * 侧边栏「待确认变更」卡片区 —— Human-in-the-loop 的主确认入口。
 * - pending：描述 + 字段级 Diff（16:00–17:00 → 16:30–17:30）+ [接受][拒绝]，顶部 [全部接受]；
 * - accepted（最近 5 条）：提供 [撤销] 入口（需求里的 Undo）；
 * - 日历上的虚线预览块 ✓/✗ 是快捷入口，两处共用同一组 mutations。
 * 没有待处理项且无最近接受项时整块隐藏，不打扰正常日历使用。
 */
import { describeChange, diffLines } from './format'
import {
  useAcceptAllChanges,
  useAcceptChange,
  useChanges,
  useRejectChange,
  useUndoChange,
} from './hooks'

const OP_ICONS = { create: '➕', update: '✏️', delete: '🗑️' } as const

export function ChangeCards() {
  const { data: changes = [] } = useChanges()
  const accept = useAcceptChange()
  const reject = useRejectChange()
  const acceptAll = useAcceptAllChanges()
  const undo = useUndoChange()

  const pending = changes.filter((c) => c.status === 'pending')
  const accepted = changes.filter((c) => c.status === 'accepted').slice(0, 5)
  if (pending.length === 0 && accepted.length === 0) return null

  const busy = accept.isPending || reject.isPending || acceptAll.isPending || undo.isPending
  const lastError = acceptAll.error ?? accept.error ?? reject.error ?? undo.error

  return (
    <section className="change-cards">
      {pending.length > 0 && (
        <header className="change-head">
          <h2>⚠️ {pending.length} 条变更待确认</h2>
          <button
            type="button"
            className="btn btn--primary btn--mini"
            disabled={busy}
            onClick={() => acceptAll.mutate(undefined)}
          >
            全部接受
          </button>
        </header>
      )}

      {lastError && <div className="error-text">{lastError.message}</div>}

      {pending.map((c) => {
        const lines = diffLines(c)
        return (
          <div key={c.id} className={`change-card change-card--${c.operation}`}>
            <div className="change-title">
              {OP_ICONS[c.operation]} {describeChange(c)}
            </div>
            {lines.map((line, i) => (
              <div key={i} className="diff-line">
                <span className="diff-label">{line.label}</span>
                {line.before != null && (
                  <>
                    <span className="diff-before">{line.before}</span>
                    <span className="diff-arrow">→</span>
                  </>
                )}
                <span className="diff-after">{line.after}</span>
              </div>
            ))}
            <div className="change-actions">
              <button
                type="button"
                className="btn btn--mini btn--accept"
                disabled={busy}
                onClick={() => accept.mutate(c.id)}
              >
                接受
              </button>
              <button
                type="button"
                className="btn btn--mini btn--reject"
                disabled={busy}
                onClick={() => reject.mutate(c.id)}
              >
                拒绝
              </button>
            </div>
          </div>
        )
      })}

      {accepted.length > 0 && (
        <div className="change-recent">
          <h3>最近已应用</h3>
          {accepted.map((c) => (
            <div key={c.id} className="change-recent-item">
              <span>
                {OP_ICONS[c.operation]} {describeChange(c)}
              </span>
              <button
                type="button"
                className="btn btn--mini"
                disabled={busy}
                onClick={() => undo.mutate(c.id)}
              >
                撤销
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
