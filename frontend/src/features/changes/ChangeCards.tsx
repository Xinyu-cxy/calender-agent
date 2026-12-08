/**
 * 「待确认变更」卡片区 —— Human-in-the-loop 的主确认入口，位于 chat 输入框上方。
 * - pending：描述 + 字段级 Diff + [接受][拒绝]，顶部 [全部接受]；
 * - 已应用：只汇总展示当前对话最近一条有变更的用户消息（不写具体标题），
 *   右侧圆形撤销按钮一键撤销该消息的整批变更；
 * - 日历虚线预览块 ✓/✗ 是快捷入口，共用同一组 mutations。
 * 无待确认且无本次对话已应用变更时整块隐藏。
 */
import { useMemo } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import {
  describeChange,
  diffLines,
  mostRecentMessageChanges,
  pendingChangesForConversation,
  summarizeChangeBatch,
} from './format'
import {
  useAcceptAllChanges,
  useAcceptChange,
  useChanges,
  useIsChangeActionPending,
  useRejectChange,
} from './hooks'

const OP_ICONS = { create: '➕', update: '✏️', delete: '🗑️' } as const

interface Props {
  /** 当前对话 id：「最近已应用」只统计这个对话产生的变更 */
  conversationId: number | null
}

export function ChangeCards({ conversationId }: Props) {
  const { data: changes = [] } = useChanges()
  const accept = useAcceptChange()
  const reject = useRejectChange()
  const acceptAll = useAcceptAllChanges()
  const changeActionBusy = useIsChangeActionPending()
  const queryClient = useQueryClient()

  const pending = useMemo(
    () => pendingChangesForConversation(changes, conversationId),
    [changes, conversationId],
  )
  const latestPending = useMemo(() => mostRecentMessageChanges(pending), [pending])
  const recent = useMemo(() => {
    if (conversationId == null) return []
    const conversationChanges = changes.filter(
      (c) => c.status === 'accepted' && c.conversation_id === conversationId,
    )
    return mostRecentMessageChanges(conversationChanges)
  }, [changes, conversationId])

  const undoBatch = useMutation({
    mutationFn: async (ids: number[]) => {
      // 逆序撤销，尽量减少相互依赖导致的失败
      for (const id of [...ids].reverse()) await api.changes.undo(id)
    },
    onSuccess: () => {
      for (const key of ['changes', 'events', 'todos', 'categories']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
  })

  if (pending.length === 0 && recent.length === 0) return null

  const busy =
    changeActionBusy || accept.isPending || reject.isPending || acceptAll.isPending || undoBatch.isPending
  const lastError = acceptAll.error ?? accept.error ?? reject.error ?? undoBatch.error

  return (
    <section className="change-cards">
      {pending.length > 0 && (
        <header className="change-head">
          <h2>⚠️ {pending.length} 条变更待确认</h2>
          <button
            type="button"
            className="btn btn--primary btn--mini"
            disabled={busy}
            title="接受最近一条有变更消息的全部变更"
            onClick={() => acceptAll.mutate(latestPending.map((change) => change.id))}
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

      {recent.length > 0 && (
        <div className="change-recent">
          <span className="change-recent-text">{summarizeChangeBatch(recent)}</span>
          <button
            type="button"
            className="send-btn send-btn--undo"
            title="撤销最近一条有更改的消息"
            disabled={busy}
            onClick={() => undoBatch.mutate(recent.map((c) => c.id))}
          >
            ↺
          </button>
        </div>
      )}
    </section>
  )
}
