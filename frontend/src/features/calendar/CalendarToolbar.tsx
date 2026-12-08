/**
 * 日历工具栏 —— 一体式日历卡片的头部（不再是独立悬浮胶囊）。
 * 待办开关、Todo 浮层已移除（待办固定驻留在右侧面板上方 1/3）。
 * 左右箭头在所有视图都保留：月视图下按箭头 = 标准月与月之间的精确跳动，
 * 而滚轮是无缝连续滚动（见 MonthView）。
 */
import { addDays, addHours, format, startOfWeek } from 'date-fns'
import { zhCN } from 'date-fns/locale'
import { parseDateOnly, toInputValue } from '../../api/datetime'
import { useUiStore } from '../../store/uiStore'
import type { ViewType } from '../../store/uiStore'

const VIEW_LABELS: Record<ViewType, string> = { day: '日', week: '周', month: '月' }

export function CalendarToolbar() {
  const view = useUiStore((s) => s.view)
  const currentDate = useUiStore((s) => s.currentDate)
  const setView = useUiStore((s) => s.setView)
  const setCurrentDate = useUiStore((s) => s.setCurrentDate)
  const navigate = useUiStore((s) => s.navigate)
  const goToday = useUiStore((s) => s.goToday)
  const openCreateDialog = useUiStore((s) => s.openCreateDialog)

  const date = parseDateOnly(currentDate)

  let title: string
  if (view === 'day') {
    title = format(date, 'yyyy年M月d日 EEEE', { locale: zhCN })
  } else if (view === 'week') {
    const weekStart = startOfWeek(date, { weekStartsOn: 1 })
    title = `${format(weekStart, 'M月d日')} – ${format(addDays(weekStart, 6), 'M月d日')}`
  } else {
    title = format(date, 'yyyy年M月')
  }

  function handleNewEvent() {
    const start = addHours(parseDateOnly(currentDate), 9) // 默认当天 09:00 - 10:00
    openCreateDialog({
      defaultStart: toInputValue(start),
      defaultEnd: toInputValue(addHours(start, 1)),
    })
  }

  return (
    <header className="toolbar">
      <div className="toolbar-group">
        <button type="button" className="btn btn--pill" onClick={goToday}>
          今天
        </button>
        <button type="button" className="btn btn--icon" onClick={() => navigate(-1)} title="上一页">
          ‹
        </button>
        <button type="button" className="btn btn--icon" onClick={() => navigate(1)} title="下一页">
          ›
        </button>
        <h2 className="toolbar-title">{title}</h2>
      </div>

      <div className="toolbar-group toolbar-right">
        <input
          type="date"
          className="date-input"
          value={currentDate}
          onChange={(e) => {
            if (e.target.value) setCurrentDate(e.target.value)
          }}
          aria-label="选择日期"
        />
        <button type="button" className="btn" onClick={handleNewEvent}>
          + 新建日程
        </button>
        <div className="view-switch">
          {(Object.keys(VIEW_LABELS) as ViewType[]).map((v) => (
            <button
              key={v}
              type="button"
              className={view === v ? 'active' : ''}
              onClick={() => setView(v)}
            >
              {VIEW_LABELS[v]}
            </button>
          ))}
        </div>
      </div>
    </header>
  )
}
