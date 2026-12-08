/** 变更描述/Diff/预览定位的单测。 */
import { describe, expect, it } from 'vitest'
import type { PendingChangeDTO } from '../../api/types'
import {
  describeChange,
  diffLines,
  fmtRange,
  ghostRange,
  mostRecentMessageChanges,
  pendingChangesForConversation,
  summarizeChangeBatch,
} from './format'

function change(partial: Partial<PendingChangeDTO>): PendingChangeDTO {
  return {
    id: 1,
    entity_type: 'event',
    operation: 'create',
    entity_id: null,
    payload: {},
    entity_snapshot: null,
    preview_events: null,
    status: 'pending',
    conversation_id: null,
    source_message_id: null,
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

describe('series 变更', () => {
  it('描述包含课表名与节数', () => {
    const c = change({
      entity_type: 'series',
      payload: {
        series_name: '2026秋季课表',
        term_start: '2026-09-07',
        term_end: '2027-01-15',
        instance_count: 96,
      },
    })
    expect(describeChange(c)).toBe('新建课表「2026秋季课表」（共 96 节课）')
    expect(diffLines(c)).toEqual([{ label: '学期', after: '2026-09-07 ~ 2027-01-15' }])
  })

  it('无 instance_count 时回退用 preview_events 数量', () => {
    const c = change({
      entity_type: 'series',
      payload: { series_name: '课表' },
      preview_events: [
        { title: 'a', start_at: '', end_at: '', location: '', category_id: null },
        { title: 'b', start_at: '', end_at: '', location: '', category_id: null },
      ],
    })
    expect(describeChange(c)).toBe('新建课表「课表」（共 2 节课）')
  })
})

describe('preference 变更', () => {
  it('描述与字段级 Diff', () => {
    const c = change({
      entity_type: 'preference',
      operation: 'update',
      payload: {
        sleep_start: '22:30',
        busy_windows: [{ start: '12:00', end: '14:00', label: '午休' }],
      },
      entity_snapshot: { sleep_start: '23:00', busy_windows: [] },
    })
    expect(describeChange(c)).toBe('更新学习偏好')
    expect(diffLines(c)).toEqual([
      { label: '最晚学习', before: '23:00', after: '22:30' },
      { label: '固定占用', before: '无', after: '12:00-14:00(午休)' },
    ])
  })
})

describe('summarizeChangeBatch', () => {
  it('只聚合数量不写标题', () => {
    const list = [
      change({ entity_type: 'event', operation: 'create', payload: { title: 'A' } }),
      change({ id: 2, entity_type: 'event', operation: 'create', payload: { title: 'B' } }),
      change({ id: 3, entity_type: 'todo', operation: 'delete', payload: {}, entity_snapshot: { title: 'C' } }),
    ]
    expect(summarizeChangeBatch(list)).toBe('新建 2 日程，删除 1 待办')
  })

  it('课表批量按实例数计', () => {
    const list = [
      change({
        entity_type: 'series',
        payload: { series_name: '课表', instance_count: 66 },
      }),
    ]
    expect(summarizeChangeBatch(list)).toBe('新建 66 日程')
  })
})

describe('mostRecentMessageChanges', () => {
  it('只保留最近一条产生变更的用户消息', () => {
    const list = [
      change({ id: 1, source_message_id: 10 }),
      change({ id: 2, source_message_id: 10 }),
      change({ id: 3, source_message_id: 14 }),
    ]
    expect(mostRecentMessageChanges(list).map((item) => item.id)).toEqual([3])
  })

  it('兼容尚未关联用户消息的旧变更记录', () => {
    const list = [change({ id: 1 }), change({ id: 2 })]
    expect(mostRecentMessageChanges(list)).toEqual(list)
  })
})

describe('pendingChangesForConversation', () => {
  it('只返回当前对话的待确认变更', () => {
    const list = [
      change({ id: 1, status: 'pending', conversation_id: 10 }),
      change({ id: 2, status: 'pending', conversation_id: 10, source_message_id: 15 }),
      change({ id: 3, status: 'pending', conversation_id: 11 }),
      change({ id: 4, status: 'accepted', conversation_id: 10 }),
    ]
    expect(pendingChangesForConversation(list, 10).map((item) => item.id)).toEqual([1, 2])
  })

  it('新对话不继承待确认变更', () => {
    const list = [change({ id: 1, status: 'pending', conversation_id: 10 })]
    expect(pendingChangesForConversation(list, null)).toEqual([])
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
