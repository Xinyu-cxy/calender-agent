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
})
