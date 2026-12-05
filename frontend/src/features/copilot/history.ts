/**
 * 持久化转录 -> UI 渲染项的转换（纯函数，配套单测 history.test.ts）。
 *
 * 后端存的转录包含完整 Agent 过程（user / assistant+tool_calls / tool / assistant），
 * UI 只关心可读形态：用户气泡、助手气泡、工具状态 chip、错误提示。
 */
import type { ChatMessageDTO } from '../../api/types'

export type ChatItem =
  | { kind: 'user'; text: string }
  | { kind: 'assistant'; text: string; streaming?: boolean }
  | { kind: 'tool'; name: string; status: 'start' | 'end'; summary?: string }
  | { kind: 'error'; text: string }

/** 工具名 -> 用户可读文案（新工具上线时在这里补；auto_apply 为自动模式的虚拟条目） */
export const TOOL_LABELS: Record<string, string> = {
  query_events: '查询日程',
  query_todos: '查询待办',
  propose_event_changes: '提议日程变更',
  propose_todo_changes: '提议待办变更',
  auto_apply: '自动应用',
}

/** 工具结果 JSON -> 一行摘要（与后端 loop._summarize 同口径） */
export function summarizeToolResult(toolName: string | null, content: string): string {
  try {
    const data = JSON.parse(content) as { error?: string; count?: number }
    if (typeof data.error === 'string') return `失败：${data.error}`
    if (toolName === 'query_events') return `查到 ${data.count ?? 0} 条日程`
    if (toolName === 'query_todos') return `查到 ${data.count ?? 0} 条待办`
  } catch {
    // 非 JSON 结果走兜底文案
  }
  return '执行完成'
}

export function historyToItems(messages: ChatMessageDTO[]): ChatItem[] {
  const items: ChatItem[] = []
  for (const m of messages) {
    if (m.role === 'user') {
      if (m.content) items.push({ kind: 'user', text: m.content })
    } else if (m.role === 'assistant') {
      // 带 tool_calls 的 assistant 消息没有可读文本，其信息由随后的 tool 消息呈现
      if (m.content) items.push({ kind: 'assistant', text: m.content })
    } else if (m.role === 'tool') {
      items.push({
        kind: 'tool',
        name: m.tool_name ?? '工具',
        status: 'end',
        summary: summarizeToolResult(m.tool_name, m.content),
      })
    }
  }
  return items
}
