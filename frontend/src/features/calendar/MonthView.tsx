/**
 * 月视图（无缝滚动版，2026-12-08 用户反馈重构）：
 *
 * - 多个「月页」垂直堆叠在一个原生滚动容器里，scroll-snap 逐月吸附——
 *   滚轮/触控板滚动是连续自然的（不再是一个 notch 跳一个月的离散翻页）；
 * - 工具栏左右箭头 / 今天 / 日期选择 = 「外部导航」，精确跳到标准月页
 *   （滚动位置平滑滚动到目标月，窗口外的月份会先重建窗口再瞬时对齐）；
 * - IntersectionObserver 检测当前吸附的月页，把月份回写 currentDate，
 *   保证工具栏标题与日/周视图联动（回写带 scrollSyncRef 标记，避免与
 *   外部导航的滚动逻辑互相触发成环）。
 *
 * 渲染窗口：锚点月前 6 个月 ~ 后 18 个月（共 25 页，约两年余量）；
 * 外部导航到窗口外时以新月份重新锚定，滚动本身不移动窗口（避免跳动）。
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import {
  addDays,
  addMonths,
  endOfDay,
  endOfMonth,
  format,
  isSameMonth,
  startOfDay,
  startOfMonth,
  startOfWeek,
} from 'date-fns'
import { apiToLocal, parseDateOnly } from '../../api/datetime'
import { useUiStore } from '../../store/uiStore'
import { useEventsInRange } from './hooks'

const WEEK_HEADS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const MAX_CHIPS = 3
const WINDOW_BEFORE = 6
const WINDOW_AFTER = 18

export function MonthView() {
  const currentDate = useUiStore((s) => s.currentDate)
  const setCurrentDate = useUiStore((s) => s.setCurrentDate)
  const setView = useUiStore((s) => s.setView)
  const openEditDialog = useUiStore((s) => s.openEditDialog)

  const containerRef = useRef<HTMLDivElement>(null)
  const scrollSyncRef = useRef<string | null>(null) // 由滚动回写的月份（外部导航订阅跳过）
  const pendingJumpRef = useRef<string | null>(null) // 窗口重建后需要瞬时对齐的月份

  // 渲染窗口锚点：仅外部导航（箭头/今天/日期/视图切换）时重建
  const [windowStart, setWindowStart] = useState(() =>
    startOfMonth(addMonths(parseDateOnly(currentDate), -WINDOW_BEFORE)),
  )
  const pages = useMemo(() => {
    const months = Array.from(
      { length: WINDOW_BEFORE + WINDOW_AFTER + 1 },
      (_, i) => addMonths(windowStart, i),
    )
    return months.map((month) => {
      const gridStart = startOfWeek(startOfMonth(month), { weekStartsOn: 1 })
      return {
        month,
        ym: format(month, 'yyyy-MM'),
        cells: Array.from({ length: 42 }, (_, i) => addDays(gridStart, i)),
      }
    })
  }, [windowStart])

  // 整个窗口一次性取数（前后各多一周，覆盖月格跨月的边角单元格）
  const { data: allEvents = [], isError } = useEventsInRange(
    startOfDay(addDays(startOfMonth(pages[0].month), -7)),
    endOfDay(addDays(endOfMonth(pages[pages.length - 1].month), 7)),
  )

  const byDayKey = useMemo(() => {
    const map = new Map<string, typeof allEvents>()
    for (const e of allEvents) {
      const key = format(apiToLocal(e.start_at), 'yyyy-MM-dd')
      const list = map.get(key)
      if (list) list.push(e)
      else map.set(key, [e])
    }
    for (const list of map.values()) list.sort((a, b) => a.start_at.localeCompare(b.start_at))
    return map
  }, [allEvents])

  function scrollToYm(ym: string, behavior: ScrollBehavior) {
    const c = containerRef.current
    if (!c) return
    const el = c.querySelector<HTMLElement>(`.month-page[data-ym="${ym}"]`)
    if (el) c.scrollTo({ top: el.offsetTop, behavior })
  }

  // pages 的最新引用：给 store 订阅回调使用（回调不随渲染重建，须读 ref）
  const pagesRef = useRef(pages)
  useEffect(() => {
    pagesRef.current = pages
  }, [pages])

  // 首次挂载：瞬时对齐到当前月（纯 DOM 副作用）
  useEffect(() => {
    scrollToYm(useUiStore.getState().currentDate.slice(0, 7), 'auto')
  }, [])

  // 窗口重建后瞬时对齐
  useEffect(() => {
    if (pendingJumpRef.current) {
      scrollToYm(pendingJumpRef.current, 'auto')
      pendingJumpRef.current = null
    }
  }, [windowStart])

  // 外部导航（箭头/今天/日期选择/视图切换）：订阅 store 变化而非 effect 监听，
  // 回调属于"事件"语境，可安全 setState；滚动回写的变化经 scrollSyncRef 识别后跳过
  useEffect(() => {
    const unsub = useUiStore.subscribe((state, prev) => {
      if (state.currentDate === prev.currentDate) return
      const ym = state.currentDate.slice(0, 7)
      if (scrollSyncRef.current === ym) {
        scrollSyncRef.current = null
        return
      }
      const inWindow = pagesRef.current.some((p) => p.ym === ym)
      if (!inWindow) {
        pendingJumpRef.current = ym
        setWindowStart(startOfMonth(addMonths(parseDateOnly(state.currentDate), -WINDOW_BEFORE)))
      } else {
        scrollToYm(ym, 'smooth')
      }
    })
    return unsub
  }, [])

  // 滚动吸附检测：可见占比最高的月页 -> 回写 currentDate（保留"日"，钳制到月末）
  useEffect(() => {
    const c = containerRef.current
    if (!c) return
    const io = new IntersectionObserver(
      (entries) => {
        let best: IntersectionObserverEntry | null = null
        for (const en of entries) {
          if (en.isIntersecting && (!best || en.intersectionRatio > best.intersectionRatio)) {
            best = en
          }
        }
        if (!best || best.intersectionRatio < 0.55) return
        const ym = (best.target as HTMLElement).dataset.ym
        const cur = useUiStore.getState().currentDate
        if (!ym || ym === cur.slice(0, 7)) return
        scrollSyncRef.current = ym
        const [y, m] = ym.split('-').map(Number)
        const daysIn = new Date(y, m, 0).getDate()
        const day = Math.min(Number(cur.slice(8, 10)), daysIn)
        setCurrentDate(`${ym}-${String(day).padStart(2, '0')}`)
      },
      { root: c, threshold: [0.55, 0.75, 1] },
    )
    c.querySelectorAll('.month-page').forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [pages, setCurrentDate])

  return (
    <div className="monthview-wrap">
      {isError && <div className="error-banner">无法连接后端，请先启动 API 服务（端口 8000）</div>}
      <div className="monthview" ref={containerRef}>
        {pages.map((page) => (
          <section key={page.ym} className="month-page" data-ym={page.ym}>
            <div className="month-page-head">
              <h3>{format(page.month, 'yyyy年M月')}</h3>
            </div>
            <div className="monthview-head">
              {WEEK_HEADS.map((w) => (
                <div key={w} className="monthview-head-cell">
                  {w}
                </div>
              ))}
            </div>
            <div className="monthview-grid">
              {page.cells.map((day) => {
                const key = format(day, 'yyyy-MM-dd')
                const dayEvents = byDayKey.get(key) ?? []
                const visible = dayEvents.slice(0, MAX_CHIPS)
                const more = dayEvents.length - visible.length
                const cellClass = [
                  'month-cell',
                  isSameMonth(day, page.month) ? '' : 'month-cell--other',
                  key === format(new Date(), 'yyyy-MM-dd') ? 'month-cell--today' : '',
                ]
                  .filter(Boolean)
                  .join(' ')

                return (
                  <div
                    key={key}
                    className={cellClass}
                    title="点击查看日视图"
                    onClick={() => {
                      setCurrentDate(day)
                      setView('day')
                    }}
                  >
                    <div className="month-cell-head">
                      <span className="month-cell-num">{format(day, 'd')}</span>
                      {dayEvents.length > 0 && (
                        <span className="month-cell-count">{dayEvents.length} 项</span>
                      )}
                    </div>
                    {visible.map((e) => (
                      <button
                        key={e.id}
                        type="button"
                        className="month-chip"
                        style={{ '--chip-color': e.category?.color ?? '#64748b' } as CSSProperties}
                        onClick={(ev) => {
                          ev.stopPropagation()
                          openEditDialog(e.id)
                        }}
                      >
                        <span className="dot" />
                        {format(apiToLocal(e.start_at), 'HH:mm')} {e.title}
                      </button>
                    ))}
                    {more > 0 && <span className="month-more">还有 {more} 项…</span>}
                  </div>
                )
              })}
            </div>
          </section>
        ))}
      </div>
    </div>
  )
}
