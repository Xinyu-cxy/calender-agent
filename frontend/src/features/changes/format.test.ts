/** 变更描述/Diff/预览定位的单测。 */
import { describe, expect, it } from 'vitest'
import type { PendingChangeDTO } from '../../api/types'
import { describeChange, diffLines, fmtRange, ghostRange } from './format'

function change(partial: Partial<PendingChangeDTO>): PendingChangeDTO {
  return {
    id: 1,
    entity_type: 'event',
    operation: 'create',
    entity_id: null,
    payload: {},
    entity_snapshot: null,
    status: 'pending',
    conversation_id: null,
    created_at: '',
    resolved_at: null,
    ...partial,
  }
}

describe('fmtRange', () => {
  it('同天区间只写一次日期', () => {
    expect(fmtRange('2026-12-08T16:00:00', '2026-12-08T17:30:00')).toBe('12/8 16:00–17:30')
  })
  it('跨天区间两侧都带日期', () => {
    expect(fmtRange('2026-12-08T23:00:00', '2026-12-09T01:00:00')).toBe('12/8 23:00–12/9 01:00')
  })
})

describe('describeChange', () => {
  it('create 标题来自 payload', () => {
    expect(describeChange(change({ payload: { title: '会议' } }))).toBe('新建日程「会议」')
  })
  it('update 标题来自快照', () => {
    expect(
      describeChange(change({ operation: 'update', entity_snapshot: { title: '评审' } })),
    ).toBe('修改日程「评审」')
  })
  it('todo delete', () => {
    expect(
      describeChange(
        change({ entity_type: 'todo', operation: 'delete', entity_snapshot: { title: '买牛奶' } }),
      ),
    ).toBe('删除待办「买牛奶」')
  })
})

describe('diffLines', () => {
  it('时间修改产生 before → after', () => {
    const lines = diffLines(
      change({
        operation: 'update',
        payload: { start_at: '2026-12-08T16:30:00', end_at: '2026-12-08T17:30:00' },
        entity_snapshot: {
          title: '会议',
          start_at: '2026-12-08T16:00:00',
          end_at: '2026-12-08T17:00:00',
        },
      }),
    )
    expect(lines).toEqual([
      { label: '时间', before: '12/8 16:00–17:00', after: '12/8 16:30–17:30' },
    ])
  })

  it('未变化的字段不出现在 Diff 中', () => {
    const lines = diffLines(
      change({
        operation: 'update',
        payload: { title: '同名', location: '教三301' },
        entity_snapshot: { title: '同名', location: '', start_at: '2026-12-08T16:00:00', end_at: '2026-12-08T17:00:00' },
      }),
    )
    expect(lines).toEqual([{ label: '地点', before: '—', after: '教三301' }])
  })

  it('create/delete 没有 Diff', () => {
    expect(diffLines(change({ operation: 'create' }))).toEqual([])
    expect(diffLines(change({ operation: 'delete' }))).toEqual([])
  })
})

describe('ghostRange', () => {
  it('create 用 payload 定位', () => {
    const r = ghostRange(
      change({ payload: { start_at: '2026-12-09T16:00:00', end_at: '2026-12-09T17:00:00' } }),
    )
    expect(r?.start.getHours()).toBe(16)
    expect(r?.end.getHours()).toBe(17)
  })

  it('update 缺省字段回退到快照（只改标题时仍能定位）', () => {
    const r = ghostRange(
      change({
        operation: 'update',
        payload: { title: '新标题' },
        entity_snapshot: { start_at: '2026-12-08T16:00:00', end_at: '2026-12-08T17:00:00' },
      }),
    )
    expect(r?.start.getDate()).toBe(8)
  })

  it('delete 用快照定位', () => {
    const r = ghostRange(
      change({
        operation: 'delete',
        entity_snapshot: { start_at: '2026-12-08T16:00:00', end_at: '2026-12-08T17:00:00' },
      }),
    )
    expect(r?.end.getHours()).toBe(17)
  })
})
