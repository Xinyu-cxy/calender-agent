/**
 * 应用布局壳（Liquid Glass 版）：
 *
 * ┌──────── calendar-pane（一体玻璃卡片）────────┐┃┌───── chat-pane（全高）────┐
 * │ 工具栏(今天/箭头/日期/新建/视图) —— 卡片头部   │┃│ Todo 面板（固定 1/3 高）   │
 * │ 日历视图(日/周/月) —— 卡片内容区              │┃│ AI 对话（其余高度）        │
 * └────────────────────────────────────────────┘┃│ · 左缘拖宽 · 可整体隐藏    │
 *                                                ┃└───────────────────────────┘
 * 日历与控制板一体（用户反馈 2026-12-08）；chat 宽度/显隐持久化 localStorage。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { MouseEvent as ReactMouseEvent } from 'react'
import { addDays, startOfWeek } from 'date-fns'
import { parseDateOnly } from './api/datetime'
import { CalendarToolbar } from './features/calendar/CalendarToolbar'
import { EventDialog } from './features/calendar/EventDialog'
import { MonthView } from './features/calendar/MonthView'
import { TimeGridView } from './features/calendar/TimeGridView'
import { CopilotPanel } from './features/copilot/CopilotPanel'
import { TodoDialog } from './features/todo/TodoDialog'
import { TodoPanel } from './features/todo/TodoPanel'
import { useUiStore } from './store/uiStore'

const CHAT_WIDTH_KEY = 'planner.chatWidth'
const CHAT_HIDDEN_KEY = 'planner.chatHidden'
const CHAT_MIN = 300
const CHAT_MAX = 720

function loadPositive(key: string, fallback: number): number {
  const n = Number(localStorage.getItem(key))
  return Number.isFinite(n) && n > 0 ? n : fallback
}

function App() {
  const view = useUiStore((s) => s.view)
  const currentDate = useUiStore((s) => s.currentDate)

  const [chatWidth, setChatWidth] = useState(() => loadPositive(CHAT_WIDTH_KEY, 340))
  const [chatHidden, setChatHidden] = useState(() => localStorage.getItem(CHAT_HIDDEN_KEY) === '1')
  const [dragging, setDragging] = useState(false)
  const draggingRef = useRef(false)

  useEffect(() => {
    localStorage.setItem(CHAT_WIDTH_KEY, String(chatWidth))
  }, [chatWidth])
  useEffect(() => {
    localStorage.setItem(CHAT_HIDDEN_KEY, chatHidden ? '1' : '0')
  }, [chatHidden])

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

  function startResize(e: ReactMouseEvent<HTMLDivElement>) {
    e.preventDefault()
    const startX = e.clientX
    const startWidth = chatWidth
    draggingRef.current = true
    setDragging(true)
    const onMove = (ev: MouseEvent) => {
      if (!draggingRef.current) return
      const next = startWidth + (startX - ev.clientX)
      setChatWidth(Math.min(CHAT_MAX, Math.max(CHAT_MIN, next)))
    }
    const onUp = () => {
      draggingRef.current = false
      setDragging(false)
      document.removeEventListener('mousemove', onMove)
      document.removeEventListener('mouseup', onUp)
    }
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  }

  return (
    <div className={`app${dragging ? ' app--dragging' : ''}`}>
      {/* 日历与控制板一体：工具栏是卡片的头部，视图是卡片的内容 */}
      <div className="glass-card calendar-pane">
        <CalendarToolbar />
        <main className="calendar-area">
          {view === 'month' ? <MonthView /> : <TimeGridView days={days} />}
        </main>
      </div>

      {chatHidden ? (
        // 收起态：屏幕右缘的圆形玻璃气泡（Apple 侧板收起样式）
        <button
          type="button"
          className="side-bubble side-bubble--fixed"
          onClick={() => setChatHidden(false)}
          title="展开待办与 AI 助手"
          aria-label="展开侧板"
        >
          ‹
        </button>
      ) : (
        <>
          <div
            className={`chat-resizer${dragging ? ' chat-resizer--active' : ''}`}
            onMouseDown={startResize}
            title="拖动调整侧板宽度"
          />
          {/* 右列 = 两张与日历卡片同高的独立玻璃卡片：待办(1/3) + 对话(2/3) */}
          <div className="right-col" style={{ width: chatWidth }}>
            <button
              type="button"
              className="side-bubble"
              onClick={() => setChatHidden(true)}
              title="收起侧板"
              aria-label="收起侧板"
            >
              ›
            </button>
            <section className="glass-card todo-card">
              <TodoPanel />
            </section>
            <section className="glass-card chat-card">
              <CopilotPanel />
            </section>
          </div>
        </>
      )}

      <EventDialog />
      <TodoDialog />
    </div>
  )
}

export default App
