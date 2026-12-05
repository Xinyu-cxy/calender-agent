/**
 * 与后端 schemas 对齐的数据类型（backend/app/schemas/）。
 * 阶段 2 先手动同步；若后续字段变动频繁，可引入 openapi-typescript 自动生成。
 * 2026-12-05 用户反馈调整：Todo 去掉优先级/分类；Category 去掉 icon（颜色是唯一标识）。
 */

export interface Category {
  id: number
  name: string
  color: string // '#RRGGBB'
  created_at: string
  updated_at: string
}

export interface CategoryCreatePayload {
  name: string
  color: string
}

/** 对应后端 Event（避开 DOM 的全局 Event 类型名，加 Calendar 前缀） */
export interface CalendarEvent {
  id: number
  title: string
  description: string
  location: string
  start_at: string // ISO naive 本地时间，如 '2026-12-05T14:00:00'（无时区后缀）
  end_at: string
  category_id: number | null
  series_id: number | null
  source: 'manual' | 'agent'
  created_at: string
  updated_at: string
  category: Category | null
}

export type TodoStatus = 'pending' | 'done'

export interface Todo {
  id: number
  title: string
  description: string
  due_at: string | null
  status: TodoStatus
  estimate_minutes: number | null
  source: 'manual' | 'agent'
  created_at: string
  updated_at: string
}

export interface EventCreatePayload {
  title: string
  start_at: string
  end_at: string
  description?: string
  location?: string
  category_id?: number | null
}

export type EventUpdatePayload = Partial<EventCreatePayload>

export interface TodoCreatePayload {
  title: string
  description?: string
  due_at?: string | null
  estimate_minutes?: number | null
}

export type TodoUpdatePayload = Partial<TodoCreatePayload> & { status?: TodoStatus }

/** 会话摘要（GET /api/conversations） */
export interface ConversationSummary {
  id: number
  title: string
  created_at: string
  updated_at: string
}

/** 对话转录消息（GET /api/conversations/{id}/messages） */
export interface ChatMessageDTO {
  id: number
  role: 'user' | 'assistant' | 'tool'
  content: string
  tool_calls_json: string | null
  tool_name: string | null
  created_at: string
}
