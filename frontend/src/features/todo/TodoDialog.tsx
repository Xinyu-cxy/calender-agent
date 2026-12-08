/**
 * 新建待办弹窗（第八轮用户反馈：与「新建日程」同构，替代头部内联表单）。
 *
 * 结构沿用 EventDialog 的约定：
 * - TodoDialog：读 uiStore.todoDialog 决定是否挂载表单（false 不渲染）；
 * - TodoForm：表单本体，状态用 useState 初始值——组件只在打开时挂载，
 *   每次打开都是全新实例，无需「effect 回填」也没有残留草稿。
 */
import { useEffect, useState } from 'react'
import { inputValueToDate, toApiDateTime } from '../../api/datetime'
import { useUiStore } from '../../store/uiStore'
import { useCreateTodo } from './hooks'

export function TodoDialog() {
  const open = useUiStore((s) => s.todoDialog)
  if (!open) return null
  return <TodoForm key="todo-create" />
}

function TodoForm() {
  const closeTodoDialog = useUiStore((s) => s.closeTodoDialog)
  const createTodo = useCreateTodo()
  const [title, setTitle] = useState('')
  const [due, setDue] = useState('') // datetime-local 值，可选（留空 = 无截止时间）
  // 空值时 datetime-local 的原生占位段跟随浏览器语言，需隐藏后自绘固定格式提示（.dt-hint 覆盖层）
  const [dueFocused, setDueFocused] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Esc 关闭：监听外部系统（键盘），这是 effect 的正确用途
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeTodoDialog()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closeTodoDialog])

  function handleSave() {
    setError(null)
    const trimmed = title.trim()
    if (!trimmed) {
      setError('标题不能为空')
      return
    }
    let dueAt: string | null = null
    if (due) {
      const d = inputValueToDate(due)
      if (Number.isNaN(d.getTime())) {
        setError('时间格式不正确')
        return
      }
      dueAt = toApiDateTime(d)
    }
    createTodo.mutate(
      { title: trimmed, due_at: dueAt },
      {
        onSuccess: closeTodoDialog,
        onError: (e) => setError(e instanceof Error ? e.message : '保存失败，请重试'),
      },
    )
  }

  return (
    <div
      className="dialog-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) closeTodoDialog()
      }}
    >
      <div className="dialog" role="dialog" aria-modal="true" aria-label="新建待办">
        <h2>新建待办</h2>
        {error && <div className="dialog-error">{error}</div>}

        <div className="dialog-field">
          <label htmlFor="todo-title">标题 *</label>
          <input
            id="todo-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={200}
            placeholder="待办标题（可拖到日历排期）"
            autoFocus
          />
        </div>

        <div className="dialog-field">
          <label htmlFor="todo-due">截止</label>
          {/* placeholder 属性对 datetime-local 无效：空值且未聚焦时用覆盖层显示固定
              「yyyy/mm/dd --:--」，聚焦或已有值时恢复原生分段编辑（第八轮定版） */}
          <span className="dt-wrap">
            <input
              id="todo-due"
              type="datetime-local"
              value={due}
              onChange={(e) => setDue(e.target.value)}
              onFocus={() => setDueFocused(true)}
              onBlur={() => setDueFocused(false)}
              className={!due && !dueFocused ? 'dt-input--hinted' : undefined}
            />
            {!due && !dueFocused && (
              <span className="dt-hint" aria-hidden="true">
                yyyy/mm/dd --:--
              </span>
            )}
          </span>
        </div>

        <div className="dialog-footer">
          <div className="spacer" />
          <button
            type="button"
            className="btn"
            onClick={closeTodoDialog}
            disabled={createTodo.isPending}
          >
            取消
          </button>
          <button
            type="button"
            className="btn btn--primary"
            onClick={handleSave}
            disabled={createTodo.isPending || !title.trim()}
          >
            {createTodo.isPending ? '添加中…' : '添加'}
          </button>
        </div>
      </div>
    </div>
  )
}
