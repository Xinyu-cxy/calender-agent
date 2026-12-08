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
  plan_task?: string | null // 非空 = AI 学习规划块（可被动态重排）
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
  image_ids_json: string | null // user 消息附件 id 列表（JSON 数组字符串）
  attachments?: AttachmentDTO[] | null // 附件元数据（图片/PDF），优先使用
  created_at: string
}

/** 已上传图片元数据（POST /api/uploads） */
export interface UploadDTO {
  id: number
  filename: string
  content_type: string
  size_bytes: number
  created_at: string
}

/** 待确认变更（Human-in-the-loop，阶段 4；series 批量课表为阶段 6；preference 偏好为阶段 7） */
export type ChangeEntityType = 'event' | 'todo' | 'series' | 'preference' | 'category'
export type ChangeOperation = 'create' | 'update' | 'delete'
export type ChangeStatus = 'pending' | 'accepted' | 'rejected' | 'undone'

/** payload / entity_snapshot 的宽松字段集合（各实体字段混合，各取所需） */
export interface ChangePayload {
  id?: number
  title?: string
  description?: string
  location?: string
  start_at?: string
  end_at?: string
  category_id?: number | null
  category?: { id: number; name: string; color: string } | null
  due_at?: string | null
  estimate_minutes?: number | null
  status?: string
  source?: string
  plan_task?: string | null
  // series（课表批量）专有
  series_name?: string
  term_start?: string
  term_end?: string
  instance_count?: number
  // category（分类）专有
  name?: string
  color?: string
  // preference（学习偏好）专有
  sleep_start?: string
  sleep_end?: string
  daily_max_minutes?: number
  weekend_max_minutes?: number | null
  block_min_minutes?: number
  block_max_minutes?: number
  busy_windows?: { start: string; end: string; label?: string }[]
  notes?: string
}

/** 消息附件元数据（服务端解析好，前端按 content_type 渲染） */
export interface AttachmentDTO {
  id: number
  filename: string
  content_type: string
}

/** series 变更的后端实时展开预览（前端直接渲染，不重算日期） */
export interface SeriesPreviewEvent {
  title: string
  start_at: string
  end_at: string
  location: string
  category_id: number | null
}

export interface PendingChangeDTO {
  id: number
  entity_type: ChangeEntityType
  operation: ChangeOperation
  entity_id: number | null
  /** create=完整字段 / update=变更字段 / delete={} / series=整份课表定义 */
  payload: ChangePayload
  /** update/delete 时目标实体的当前状态（Diff 的 before 侧），create 为 null */
  entity_snapshot: ChangePayload | null
  /** entity_type='series' 时：展开后的全部课程实例 */
  preview_events: SeriesPreviewEvent[] | null
  status: ChangeStatus
  conversation_id: number | null
  source_message_id: number | null
  created_at: string
  resolved_at: string | null
}
