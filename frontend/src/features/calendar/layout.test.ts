/** 重叠布局算法单测：npm run test 运行（vitest）。 */
import { describe, expect, it } from 'vitest'
import type { CalendarEvent } from '../../api/types'
import { layoutDayEvents } from './layout'

const DAY = new Date(2026, 11, 7) // 2026-12-07 本地零点

function ev(id: number, start: string, end: string): CalendarEvent {
  return {
    id,
    title: `event-${id}`,
    description: '',
    location: '',
    start_at: `2026-12-07T${start}:00`,
    end_at: `2026-12-07T${end}:00`,
    category_id: null,
    series_id: null,
    source: 'manual',
    created_at: '',
    updated_at: '',
    category: null,
  }
}

describe('layoutDayEvents 重叠并排布局', () => {
  it('不重叠的日程各占一整列', () => {
    const result = layoutDayEvents([ev(1, '08:00', '09:00'), ev(2, '10:00', '11:00')], DAY)
    expect(result).toHaveLength(2)
    for (const r of result) {
      expect(r.column).toBe(0)
      expect(r.columns).toBe(1)
    }
    // 08:00 = 全天的 1/3 处；1 小时高 = 1/24
    expect(result[0].topPct).toBeCloseTo((8 / 24) * 100)
    expect(result[0].heightPct).toBeCloseTo((1 / 24) * 100)
  })

  it('两个部分重叠的日程分两列并排', () => {
    const result = layoutDayEvents([ev(1, '10:00', '11:00'), ev(2, '10:30', '11:30')], DAY)
    expect(result.map((r) => r.column)).toEqual([0, 1])
    expect(result.every((r) => r.columns === 2)).toBe(true)
  })

  it('链式重叠（A-B、B-C 重叠但 A-C 不重叠）共用一个簇并复用列', () => {
    const result = layoutDayEvents(
      [ev(1, '10:00', '11:00'), ev(2, '10:30', '11:30'), ev(3, '11:00', '12:00')],
      DAY,
    )
    expect(result.every((r) => r.columns === 2)).toBe(true)
    expect(result.map((r) => r.column)).toEqual([0, 1, 0])
  })

  it('完全包含的事件：开始早的在前一列', () => {
    const result = layoutDayEvents([ev(1, '11:00', '11:30'), ev(2, '10:00', '12:00')], DAY)
    const byId = Object.fromEntries(result.map((r) => [r.event.id, r]))
    expect(byId[2].column).toBe(0) // 10:00-12:00 先开始
    expect(byId[1].column).toBe(1) // 被包含的排第二列
    expect(result.every((r) => r.columns === 2)).toBe(true)
  })

  it('首尾相接（end == start）不算重叠', () => {
    const result = layoutDayEvents([ev(1, '10:00', '11:00'), ev(2, '11:00', '12:00')], DAY)
    expect(result.every((r) => r.columns === 1)).toBe(true)
  })

  it('跨天日程裁剪为当天可见部分', () => {
    const crossDay: CalendarEvent = {
      ...ev(1, '00:00', '02:00'),
      start_at: '2026-12-06T22:00:00',
      end_at: '2026-12-07T02:00:00',
    }
    const result = layoutDayEvents([crossDay], DAY)
    expect(result).toHaveLength(1)
    expect(result[0].topPct).toBe(0)
    expect(result[0].heightPct).toBeCloseTo((2 / 24) * 100)
  })

  it('当天无可见部分的日程被过滤', () => {
    const outside: CalendarEvent = {
      ...ev(1, '00:00', '01:00'),
      start_at: '2026-12-05T10:00:00',
      end_at: '2026-12-06T11:00:00',
    }
    expect(layoutDayEvents([outside], DAY)).toHaveLength(0)
  })
})
