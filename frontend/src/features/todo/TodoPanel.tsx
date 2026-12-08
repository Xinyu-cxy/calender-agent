/**
 * 侧边栏 Todo 面板：
 * - 头部「+ 新建待办」打开弹窗（第八轮用户反馈：与「新建日程」同构，
 *   替代原头部下方的内联表单，表单本体见 TodoDialog）；
 * - 状态过滤（待办/已完成），列表按 DDL 升序（后端已排序）；
 * - 勾选切换完成状态、悬停删除；
 * - 每项可拖拽（draggable）到日历时间轴 -> 转化为带时间的日程
 *   （拖拽数据经 dataTransfer 携带，落点见 TimeGridView.handleDrop）。
 * 2026-12-05 用户反馈：去掉优先级与分类展示。
 */
import { useMemo, useState } from 'react'
import type { DragEvent as ReactDragEvent } from 'react'
import { format } from 'date-fns'
import { apiToLocal } from '../../api/datetime'
import type { Todo } from '../../api/types'
import { useUiStore } from '../../store/uiStore'
import { useDeleteTodo, useTodos, useUpdateTodo } from './hooks'

type Filter = 'pending' | 'done'

const FILTER_LABELS: Record<Filter, string> = { pending: '待办', done: '已完成' }

export function TodoPanel() {
  const [filter, setFilter] = useState<Filter>('pending')
  const openTodoDialog = useUiStore((s) => s.openTodoDialog)
  const { data: todos = [], isError } = useTodos()
  const updateTodo = useUpdateTodo()
  const deleteTodo = useDeleteTodo()

  const filtered = useMemo(() => todos.filter((t) => t.status === filter), [todos, filter])

  function handleDragStart(todo: Todo, e: ReactDragEvent) {
    // 把转化日程所需字段整体带上，日历侧 drop 时无需再查
    e.dataTransfer.setData(
      'application/x-planner-todo',
      JSON.stringify({ id: todo.id, title: todo.title, estimate_minutes: todo.estimate_minutes }),
    )
    e.dataTransfer.effectAllowed = 'copy'
  }

  return (
    <section className="todo-panel">
      {/* 头部行与左侧工具栏同构且同贴卡片边缘：主按钮 + 分段筛选 + 发丝分隔线（无标题，用户要求） */}
      <header className="todo-head">
        <button type="button" className="btn" onClick={openTodoDialog}>
          + 新建待办
        </button>
        <div className="view-switch todo-filters">
          {(Object.keys(FILTER_LABELS) as Filter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? 'active' : ''} onClick={() => setFilter(f)}>
              {FILTER_LABELS[f]}
            </button>
          ))}
        </div>
      </header>

      {isError && <p className="error-text">无法加载待办（后端未启动？）</p>}

      <ul className="todo-list">
        {filtered.map((todo) => {
          const overdue = todo.status === 'pending' && todo.due_at !== null && apiToLocal(todo.due_at) < new Date()
          return (
            <li
              key={todo.id}
              className={`todo-item${todo.status === 'done' ? ' todo-item--done' : ''}`}
              draggable
              onDragStart={(e) => handleDragStart(todo, e)}
            >
              <input
                type="checkbox"
                checked={todo.status === 'done'}
                onChange={() =>
                  updateTodo.mutate({
                    id: todo.id,
                    patch: { status: todo.status === 'done' ? 'pending' : 'done' },
                  })
                }
                title={todo.status === 'done' ? '标记为未完成' : '标记为完成'}
              />
              <div className="todo-main">
                <span className="todo-title">{todo.title}</span>
                <span className="todo-meta">
                  {todo.due_at && (
                    <time className={overdue ? 'overdue' : ''}>
                      {format(apiToLocal(todo.due_at), 'M/d HH:mm')}
                      {overdue ? '（已过期）' : ''}
                    </time>
                  )}
                  {todo.estimate_minutes != null && <span>约 {todo.estimate_minutes} 分钟</span>}
                </span>
              </div>
              <button
                type="button"
                className="todo-delete"
                onClick={() => deleteTodo.mutate(todo.id)}
                title="删除待办"
              >
                ×
              </button>
            </li>
          )
        })}
        {filtered.length === 0 && !isError && (
          <li className="todo-empty">{filter === 'done' ? '还没有已完成的待办' : '暂无待办'}</li>
        )}
      </ul>
    </section>
  )
}
