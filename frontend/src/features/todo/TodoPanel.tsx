/**
 * 侧边栏 Todo 面板：
 * - 顶部输入框回车快速添加；
 * - 状态过滤（待办/已完成/全部），列表按 DDL 升序（后端已排序）；
 * - 勾选切换完成状态、悬停删除；
 * - 每项可拖拽（draggable）到日历时间轴 -> 转化为带时间的日程
 *   （拖拽数据经 dataTransfer 携带，落点见 TimeGridView.handleDrop）。
 * 2026-12-05 用户反馈：去掉优先级与分类展示。
 */
import { useMemo, useState } from 'react'
import type { DragEvent as ReactDragEvent, FormEvent } from 'react'
import { format } from 'date-fns'
import { apiToLocal } from '../../api/datetime'
import type { Todo } from '../../api/types'
import { useCreateTodo, useDeleteTodo, useTodos, useUpdateTodo } from './hooks'

type Filter = 'pending' | 'done' | 'all'

const FILTER_LABELS: Record<Filter, string> = { pending: '待办', done: '已完成', all: '全部' }

export function TodoPanel() {
  const [filter, setFilter] = useState<Filter>('pending')
  const [draft, setDraft] = useState('')
  const { data: todos = [], isError } = useTodos()
  const createTodo = useCreateTodo()
  const updateTodo = useUpdateTodo()
  const deleteTodo = useDeleteTodo()

  const filtered = useMemo(
    () => (filter === 'all' ? todos : todos.filter((t) => t.status === filter)),
    [todos, filter],
  )

  function handleAdd(e: FormEvent) {
    e.preventDefault()
    const title = draft.trim()
    if (!title) return
    createTodo.mutate({ title }, { onSuccess: () => setDraft('') })
  }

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
      <header className="todo-head">
        <h2>待办事项</h2>
        <div className="todo-filters">
          {(Object.keys(FILTER_LABELS) as Filter[]).map((f) => (
            <button key={f} type="button" className={filter === f ? 'active' : ''} onClick={() => setFilter(f)}>
              {FILTER_LABELS[f]}
            </button>
          ))}
        </div>
      </header>

      <form className="todo-add" onSubmit={handleAdd}>
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="添加待办，回车确认（可拖到日历排期）"
          maxLength={200}
          aria-label="新待办标题"
        />
      </form>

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
                      DDL {format(apiToLocal(todo.due_at), 'M/d HH:mm')}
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
          <li className="todo-empty">{filter === 'done' ? '还没有已完成的待办' : '暂无待办，享受空闲 🎉'}</li>
        )}
      </ul>
    </section>
  )
}
