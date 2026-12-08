/**
 * 持久化转录 -> UI 渲染项的转换（纯函数，配套单测 history.test.ts）。
 *
 * 后端存的转录包含完整 Agent 过程（user / assistant+tool_calls / tool / assistant），
 * UI 只关心可读形态：用户气泡、助手气泡、工具状态 chip、错误提示。
 */
import type { ChatMessageDTO } from '../../api/types'

export type ChatItem =
  | { kind: 'user'; text: string; imageIds?: number[]; files?: { id: number; filename: string }[] }
  | { kind: 'assistant'; text: string; streaming?: boolean }
  | { kind: 'tool'; name: string; status: 'start' | 'end'; summary?: string }
  | { kind: 'ask'; question: string; options: string[] }
  | { kind: 'error'; text: string }

/** 工具名 -> 用户可读文案（新工具上线时在这里补；auto_apply 为自动模式的虚拟条目） */
export const TOOL_LABELS: Record<string, string> = {
  query_events: '查询日程',
  query_todos: '查询待办',
  analyze_image: '识别图片',
  analyze_document: '解析文档',
  query_categories: '查询分类',
  propose_category_changes: '提议分类变更',
  scan_free_slots: '扫描空闲时间',
  get_preferences: '读取学习偏好',
  check_time_conflicts: '检查时间冲突',
  get_statistics: '统计分析',
  ask_user: '向你提问',
  propose_event_changes: '提议日程变更',
  propose_todo_changes: '提议待办变更',
  propose_series_events: '提议课表批量导入',
  propose_preferences: '提议更新学习偏好',
  propose_study_plan: '生成学习计划',
  propose_reschedule: '提议顺延重排',
  auto_apply: '自动应用',
}

/** 工具结果 JSON -> 一行摘要（与后端 loop._summarize 同口径） */
export function summarizeToolResult(toolName: string | null, content: string): string {
  try {
    const data = JSON.parse(content) as {
      error?: string
      count?: number
      has_conflict?: boolean
      conflicts?: unknown[]
      suggestions?: unknown[]
      user_resolution?: { decision?: string }
    }
    if (typeof data.error === 'string') return `失败：${data.error}`
    if (data.user_resolution?.decision === 'accepted') return '用户已接受变更'
    if (data.user_resolution?.decision === 'rejected') return '用户已拒绝变更'
    if (data.user_resolution?.decision === 'undone') return '用户已撤销变更'
    if (data.user_resolution?.decision === 'mixed') return '用户已处理变更'
    if (toolName === 'query_events') return `查到 ${data.count ?? 0} 条日程`
    if (toolName === 'query_todos') return `查到 ${data.count ?? 0} 条待办`
    if (toolName === 'check_time_conflicts') {
      return data.has_conflict
        ? `发现 ${data.conflicts?.length ?? 0} 个冲突，${data.suggestions?.length ?? 0} 个替代时段`
        : '该时段空闲'
    }
  } catch {
    // 非 JSON 结果走兜底文案
  }
  return '执行完成'
}

export function historyToItems(messages: ChatMessageDTO[]): ChatItem[] {
  const items: ChatItem[] = []
  for (const m of messages) {
    if (m.role === 'user') {
      if (m.content || m.image_ids_json) {
        let imageIds: number[] | undefined
        let files: { id: number; filename: string }[] | undefined
        if (m.attachments && m.attachments.length > 0) {
          // 有附件元数据：按类型分流（图片渲染缩略图，PDF 渲染文件 chip）
          imageIds = m.attachments
            .filter((a) => a.content_type.startsWith('image/'))
            .map((a) => a.id)
          const pdfs = m.attachments.filter((a) => !a.content_type.startsWith('image/'))
          files = pdfs.length > 0 ? pdfs.map((a) => ({ id: a.id, filename: a.filename })) : undefined
        } else if (m.image_ids_json) {
          // 兜底：旧消息只有 id 列表，按图片渲染
          try {
            const parsed: unknown = JSON.parse(m.image_ids_json)
            if (Array.isArray(parsed)) imageIds = parsed.map(Number).filter(Number.isFinite)
          } catch {
            // 坏数据当无图处理
          }
        }
        items.push({
          kind: 'user',
          text: m.content,
          imageIds: imageIds && imageIds.length > 0 ? imageIds : undefined,
          files,
        })
      }
    } else if (m.role === 'assistant') {
      // 带 tool_calls 的 assistant 消息没有可读文本，其信息由随后的 tool 消息呈现
      if (m.content) items.push({ kind: 'assistant', text: m.content })
    } else if (m.role === 'tool') {
      // ask_user 的结果还原成可点选的问题卡片（而不是普通工具 chip）
      if (m.tool_name === 'ask_user') {
        try {
          const d = JSON.parse(m.content) as {
            asked?: boolean
            question?: string
            options?: string[]
          }
          if (d.asked && d.question) {
            items.push({ kind: 'ask', question: d.question, options: d.options ?? [] })
            continue
          }
        } catch {
          // 解析失败退回普通 chip 展示
        }
      }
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
