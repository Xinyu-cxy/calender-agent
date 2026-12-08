/** 转录 -> 渲染项转换的单测。 */
import { describe, expect, it } from 'vitest'
import type { ChatMessageDTO } from '../../api/types'
import { historyToItems, summarizeToolResult } from './history'

function msg(partial: Partial<ChatMessageDTO>): ChatMessageDTO {
  return {
    id: 1,
    role: 'user',
    content: '',
    tool_calls_json: null,
    tool_name: null,
    image_ids_json: null,
    created_at: '',
    ...partial,
  }
}

describe('historyToItems', () => {
  it('完整转录转为用户/工具chip/助手气泡', () => {
    const items = historyToItems([
      msg({ role: 'user', content: '明天有什么安排' }),
      msg({
        role: 'assistant',
        content: '',
        tool_calls_json: '[{"function":{"name":"query_events"}}]',
      }),
      msg({ role: 'tool', tool_name: 'query_events', content: '{"count":2,"events":[]}' }),
      msg({ role: 'assistant', content: '明天有 2 条日程' }),
    ])
    expect(items).toEqual([
      { kind: 'user', text: '明天有什么安排' },
      { kind: 'tool', name: 'query_events', status: 'end', summary: '查到 2 条日程' },
      { kind: 'assistant', text: '明天有 2 条日程' },
    ])
  })

  it('工具错误的摘要', () => {
    expect(summarizeToolResult('query_events', '{"error":"boom"}')).toBe('失败：boom')
    expect(summarizeToolResult('query_todos', 'not-json')).toBe('执行完成')
  })

  it('已处理变更的摘要反映用户最终选择', () => {
    expect(
      summarizeToolResult(
        'propose_event_changes',
        '{"user_resolution":{"decision":"accepted"}}',
      ),
    ).toBe('用户已接受变更')
    expect(
      summarizeToolResult(
        'propose_event_changes',
        '{"user_resolution":{"decision":"rejected"}}',
      ),
    ).toBe('用户已拒绝变更')
  })

  it('带图片的用户消息还原 imageIds', () => {
    const items = historyToItems([
      msg({ role: 'user', content: '看看这张课表', image_ids_json: '[3,7]' }),
    ])
    expect(items[0]).toEqual({ kind: 'user', text: '看看这张课表', imageIds: [3, 7] })
  })

  it('ask_user 的工具消息还原为可点选问题卡片', () => {
    const items = historyToItems([
      msg({ role: 'user', content: '帮我安排个会' }),
      msg({
        role: 'tool',
        tool_name: 'ask_user',
        content: '{"asked":true,"question":"会议安排在几点？","options":["上午10点","下午2点"]}',
      }),
      msg({ role: 'assistant', content: '等你选择～' }),
    ])
    expect(items[1]).toEqual({
      kind: 'ask',
      question: '会议安排在几点？',
      options: ['上午10点', '下午2点'],
    })
    // ask_user 不再重复渲染为普通工具 chip
    expect(items.filter((it) => it.kind === 'tool')).toHaveLength(0)
  })

  it('check_time_conflicts 的摘要', () => {
    expect(
      summarizeToolResult(
        'check_time_conflicts',
        '{"has_conflict":true,"conflicts":[{}],"suggestions":[{},{}]}',
      ),
    ).toBe('发现 1 个冲突，2 个替代时段')
    expect(
      summarizeToolResult(
        'check_time_conflicts',
        '{"has_conflict":false,"conflicts":[],"suggestions":[]}',
      ),
    ).toBe('该时段空闲')
  })
})
