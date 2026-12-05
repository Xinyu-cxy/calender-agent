/**
 * 日程新建/编辑弹窗。
 *
 * 结构（三层，各司其职）：
 * - EventDialog：读 uiStore.dialog 决定挂载哪个表单（null 则不渲染）；
 * - EditEventLoader：编辑模式先拉取详情，数据到达后才挂载表单；
 * - EventForm：表单本体。状态用 useState 初始值 + 上层 key 重挂载来初始化，
 *   而不是「effect 里 setState 回填」——每次打开都是全新实例，
 *   既符合 React 数据流（状态在挂载时派生自 props），也没有级联渲染。
 */
import { useEffect, useState } from 'react'
import { inputValueToDate, toApiDateTime, toInputValue } from '../../api/datetime'
import type { CalendarEvent } from '../../api/types'
import { useUiStore } from '../../store/uiStore'
import type { DialogState } from '../../store/uiStore'
import { CategoryPicker } from './CategoryPicker'
import { useCategories, useCreateEvent, useDeleteEvent, useEvent, useUpdateEvent } from './hooks'

function toErrorMessage(e: unknown): string {
  return e instanceof Error ? e.message : '保存失败，请重试'
}

/** 默认开始时间：下一个整点/半点 */
function defaultCreateStart(): Date {
  const d = new Date()
  d.setSeconds(0, 0)
  d.setMinutes(d.getMinutes() < 30 ? 30 : 60)
  return d
}

export function EventDialog() {
  const dialog = useUiStore((s) => s.dialog)
  if (!dialog) return null
  if (dialog.mode === 'edit' && dialog.eventId != null) {
    return <EditEventLoader eventId={dialog.eventId} />
  }
  return <EventForm key="create" preset={dialog} />
}

function EditEventLoader({ eventId }: { eventId: number }) {
  const { data: existing, isLoading } = useEvent(eventId)
  if (isLoading || !existing) {
    return (
      <div className="dialog-overlay">
        <div className="dialog">加载中…</div>
      </div>
    )
  }
  return <EventForm key={`edit-${eventId}`} existing={existing} />
}

interface FormProps {
  preset?: DialogState
  existing?: CalendarEvent
}

function EventForm({ preset, existing }: FormProps) {
  const closeDialog = useUiStore((s) => s.closeDialog)
  const { data: categories = [] } = useCategories()
  const createEvent = useCreateEvent()
  const updateEvent = useUpdateEvent()
  const deleteEvent = useDeleteEvent()

  // useState 初始值只在挂载时计算一次；配合上层 key 重挂载实现「打开即重置」
  const [title, setTitle] = useState(existing?.title ?? preset?.presetTitle ?? '')
  const [start, setStart] = useState(() =>
    existing
      ? existing.start_at.slice(0, 16)
      : (preset?.defaultStart ?? toInputValue(defaultCreateStart())),
  )
  const [end, setEnd] = useState(() => {
    if (existing) return existing.end_at.slice(0, 16)
    if (preset?.defaultEnd) return preset.defaultEnd
    const s = preset?.defaultStart ? inputValueToDate(preset.defaultStart) : defaultCreateStart()
    return toInputValue(new Date(s.getTime() + 3_600_000)) // 默认 1 小时
  })
  const [location, setLocation] = useState(existing?.location ?? '')
  const [description, setDescription] = useState(existing?.description ?? '')
  const [categoryId, setCategoryId] = useState<number | ''>(existing?.category_id ?? '')
  const [error, setError] = useState<string | null>(null)

  // Esc 关闭：监听外部系统（键盘），这是 effect 的正确用途
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeDialog()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closeDialog])

  const pending = createEvent.isPending || updateEvent.isPending || deleteEvent.isPending

  function handleStartChange(value: string) {
    setStart(value)
    // 开始后自动保持至少 1 小时，减少一步操作
    if (value && end && inputValueToDate(end) <= inputValueToDate(value)) {
      setEnd(toInputValue(new Date(inputValueToDate(value).getTime() + 3_600_000)))
    }
  }

  function handleSave() {
    setError(null)
    if (!title.trim()) {
      setError('标题不能为空')
      return
    }
    if (!start || !end) {
      setError('请填写开始与结束时间')
      return
    }
    const startDate = inputValueToDate(start)
    const endDate = inputValueToDate(end)
    if (Number.isNaN(startDate.getTime()) || Number.isNaN(endDate.getTime())) {
      setError('时间格式不正确')
      return
    }
    if (endDate <= startDate) {
      setError('结束时间必须晚于开始时间')
      return
    }

    const payload = {
      title: title.trim(),
      start_at: toApiDateTime(startDate),
      end_at: toApiDateTime(endDate),
      location: location.trim(),
      description: description.trim(),
      category_id: categoryId === '' ? null : categoryId,
    }
    if (existing) {
      updateEvent.mutate(
        { id: existing.id, patch: payload },
        { onSuccess: closeDialog, onError: (e) => setError(toErrorMessage(e)) },
      )
    } else {
      createEvent.mutate(payload, {
        onSuccess: closeDialog,
        onError: (e) => setError(toErrorMessage(e)),
      })
    }
  }

  function handleDelete() {
    if (!existing) return
    if (!window.confirm('确定删除这条日程吗？')) return
    deleteEvent.mutate(existing.id, { onSuccess: closeDialog })
  }

  return (
    <div
      className="dialog-overlay"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) closeDialog()
      }}
    >
      <div
        className="dialog"
        role="dialog"
        aria-modal="true"
        aria-label={existing ? '编辑日程' : '新建日程'}
      >
        <h2>{existing ? '编辑日程' : '新建日程'}</h2>
        {error && <div className="dialog-error">{error}</div>}

        <div className="dialog-field">
          <label htmlFor="ev-title">标题 *</label>
          <input
            id="ev-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={200}
            placeholder="例如：高等数学 / 项目评审会"
            autoFocus
          />
        </div>

        <div className="dialog-row">
          <div className="dialog-field">
            <label htmlFor="ev-start">开始</label>
            <input
              id="ev-start"
              type="datetime-local"
              value={start}
              onChange={(e) => handleStartChange(e.target.value)}
            />
          </div>
          <div className="dialog-field">
            <label htmlFor="ev-end">结束</label>
            <input
              id="ev-end"
              type="datetime-local"
              value={end}
              onChange={(e) => setEnd(e.target.value)}
            />
          </div>
        </div>

        <div className="dialog-row">
          <div className="dialog-field">
            <label htmlFor="ev-category">分类</label>
            <CategoryPicker
              id="ev-category"
              categories={categories}
              value={categoryId}
              onChange={setCategoryId}
            />
          </div>
          <div className="dialog-field">
            <label htmlFor="ev-location">地点</label>
            <input
              id="ev-location"
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              maxLength={200}
              placeholder="可选"
            />
          </div>
        </div>

        <div className="dialog-field">
          <label htmlFor="ev-desc">备注</label>
          <textarea
            id="ev-desc"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={5000}
            placeholder="可选"
          />
        </div>

        <div className="dialog-footer">
          {existing && (
            <button type="button" className="btn btn--danger" onClick={handleDelete} disabled={pending}>
              删除
            </button>
          )}
          <div className="spacer" />
          <button type="button" className="btn" onClick={closeDialog} disabled={pending}>
            取消
          </button>
          <button type="button" className="btn btn--primary" onClick={handleSave} disabled={pending}>
            {pending ? '保存中…' : '保存'}
          </button>
        </div>
      </div>
    </div>
  )
}
