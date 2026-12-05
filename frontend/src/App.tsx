/**
 * 应用布局壳：
 * ┌─────────────── 工具栏 ───────────────┐
 * ├──────── 日历主区域 ────────┬─ 侧边栏 ─┤
 * │  日/周视图(TimeGrid)       │ Todo 面板 │
 * │  或 月视图(MonthView)      │ Copilot  │
 * └───────────────────────────┴──────────┘
 * 弹窗（EventDialog）按 uiStore.dialog 状态挂载。
 */
import { useMemo } from 'react'
import { addDays, startOfWeek } from 'date-fns'
import { parseDateOnly } from './api/datetime'
import { CalendarToolbar } from './features/calendar/CalendarToolbar'
import { EventDialog } from './features/calendar/EventDialog'
import { MonthView } from './features/calendar/MonthView'
import { TimeGridView } from './features/calendar/TimeGridView'
import { ChangeCards } from './features/changes/ChangeCards'
import { CopilotPanel } from './features/copilot/CopilotPanel'
import { TodoPanel } from './features/todo/TodoPanel'
import { useUiStore } from './store/uiStore'

function App() {
  const view = useUiStore((s) => s.view)
  const currentDate = useUiStore((s) => s.currentDate)

  // 日视图 = 1 天；周视图 = 周一起 7 天；月视图不用 TimeGrid
  const days = useMemo(() => {
    const anchor = parseDateOnly(currentDate)
    if (view === 'day') return [anchor]
    if (view === 'week') {
      const weekStart = startOfWeek(anchor, { weekStartsOn: 1 })
      return Array.from({ length: 7 }, (_, i) => addDays(weekStart, i))
    }
    return []
  }, [view, currentDate])

  return (
    <div className="app">
      <CalendarToolbar />
      <div className="app-body">
        <main className="calendar-area">{view === 'month' ? <MonthView /> : <TimeGridView days={days} />}</main>
        <aside className="sidebar">
          <TodoPanel />
          <ChangeCards />
          <CopilotPanel />
        </aside>
      </div>
      <EventDialog />
    </div>
  )
}

export default App
