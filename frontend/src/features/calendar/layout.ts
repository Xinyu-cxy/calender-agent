/**
 * 重叠日程并排布局算法（日历视图的核心纯函数，配套单测 layout.test.ts）。
 *
 * 需求：同一时段允许重叠日程，UI 并排分栏展示避免遮挡。
 *
 * 算法（经典 interval partitioning 贪心）：
 * 1. 把当天的日程换算成「距当日 0 点的分钟数」区间（跨天的裁剪到当天）；
 * 2. 按开始时间排序，切成若干「簇」：簇内日程通过重叠直接或间接相连，
 *    簇与簇之间互不重叠；
 * 3. 簇内给每条日程分配列：放入第一个「列内最后一条日程已结束」的列，
 *    放不下就新开一列；
 * 4. 每条日程宽度 = 1 / 所在簇的总列数。
 *
 * 例：A(10-11) B(10:30-11:30) C(11-12) —— A、C 不重叠但都碰到 B，
 * 属于同一簇；A 占第 0 列、B 第 1 列、C 回到第 0 列，簇宽 2 列。
 */
import type { CalendarEvent } from '../../api/types'

export interface DayEventPosition {
  event: CalendarEvent
  /** 所在列（0 起） */
  column: number
  /** 所在簇的总列数 */
  columns: number
  /** 距当日顶部位置（占全天百分比） */
  topPct: number
  /** 高度（占全天百分比） */
  heightPct: number
}

interface MinuteItem {
  event: CalendarEvent
  startMin: number
  endMin: number
}

const DAY_MINUTES = 24 * 60

function clamp(value: number, lo: number, hi: number): number {
  return Math.min(hi, Math.max(lo, value))
}

export function layoutDayEvents(events: CalendarEvent[], dayStart: Date): DayEventPosition[] {
  const dayStartMs = dayStart.getTime()

  const items: MinuteItem[] = events
    .map((event) => {
      const startMin = clamp(
        Math.floor((new Date(event.start_at).getTime() - dayStartMs) / 60_000),
        0,
        DAY_MINUTES,
      )
      const endMin = clamp(
        Math.ceil((new Date(event.end_at).getTime() - dayStartMs) / 60_000),
        0,
        DAY_MINUTES,
      )
      return { event, startMin, endMin }
    })
    .filter((item) => item.endMin > item.startMin) // 当天没有可见部分的跳过
    .sort((a, b) => a.startMin - b.startMin || b.endMin - a.endMin) // 同起点时长的在前

  const result: DayEventPosition[] = []
  let cluster: MinuteItem[] = []
  let clusterEnd = -1 // 当前簇内最大的结束时间

  const flushCluster = () => {
    if (cluster.length === 0) return
    const columnEnds: number[] = [] // 每列「最后一条日程」的结束时间
    const placed = cluster.map((item) => {
      let col = columnEnds.findIndex((end) => end <= item.startMin)
      if (col === -1) {
        col = columnEnds.length
        columnEnds.push(item.endMin)
      } else {
        columnEnds[col] = item.endMin
      }
      return { item, col }
    })
    const columns = columnEnds.length
    for (const { item, col } of placed) {
      result.push({
        event: item.event,
        column: col,
        columns,
        topPct: (item.startMin / DAY_MINUTES) * 100,
        heightPct: ((item.endMin - item.startMin) / DAY_MINUTES) * 100,
      })
    }
    cluster = []
    clusterEnd = -1
  }

  for (const item of items) {
    // 与前面所有日程都无重叠 -> 当前簇结束，开新簇（首尾相接不算重叠）
    if (cluster.length > 0 && item.startMin >= clusterEnd) flushCluster()
    cluster.push(item)
    clusterEnd = Math.max(clusterEnd, item.endMin)
  }
  flushCluster()

  return result
}
