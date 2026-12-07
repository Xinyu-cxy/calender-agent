/**
 * 后端 REST API 封装：统一的 fetch、JSON 解析与错误处理。
 * 组件一律通过 TanStack Query hooks（features 各模块的 hooks.ts）间接调用这里，
 * 不要在组件里直接 fetch。
 */
import type {
  CalendarEvent,
  Category,
  CategoryCreatePayload,
  ChangeStatus,
  ChatMessageDTO,
  ConversationSummary,
  EventCreatePayload,
  EventUpdatePayload,
  PendingChangeDTO,
  Todo,
  TodoCreatePayload,
  TodoStatus,
  TodoUpdatePayload,
  UploadDTO,
} from './types'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') detail = body.detail
    } catch {
      // 错误响应不是 JSON 时保持默认 detail
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

function toQuery(params: Record<string, string | number | undefined | null>): string {
  const sp = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) sp.set(key, String(value))
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

export const api = {
  categories: {
    list: () => request<Category[]>('/categories'),
    create: (payload: CategoryCreatePayload) =>
      request<Category>('/categories', { method: 'POST', body: JSON.stringify(payload) }),
  },
  events: {
    list: (params: { start?: string; end?: string; category_id?: number } = {}) =>
      request<CalendarEvent[]>(`/events${toQuery(params)}`),
    get: (id: number) => request<CalendarEvent>(`/events/${id}`),
    create: (payload: EventCreatePayload) =>
      request<CalendarEvent>('/events', { method: 'POST', body: JSON.stringify(payload) }),
    update: (id: number, payload: EventUpdatePayload) =>
      request<CalendarEvent>(`/events/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
    delete: (id: number) => request<void>(`/events/${id}`, { method: 'DELETE' }),
  },
  todos: {
    list: (params: { status?: TodoStatus | 'all' } = {}) =>
      request<Todo[]>(`/todos${toQuery(params)}`),
    create: (payload: TodoCreatePayload) =>
      request<Todo>('/todos', { method: 'POST', body: JSON.stringify(payload) }),
    update: (id: number, payload: TodoUpdatePayload) =>
      request<Todo>(`/todos/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
    delete: (id: number) => request<void>(`/todos/${id}`, { method: 'DELETE' }),
  },
  chat: {
    // 注意：POST /api/chat 是 SSE 流式接口，不走这里——见 features/copilot/api.ts
    conversations: () => request<ConversationSummary[]>('/conversations'),
    messages: (conversationId: number) =>
      request<ChatMessageDTO[]>(`/conversations/${conversationId}/messages`),
  },
  changes: {
    list: (status: ChangeStatus | 'all' = 'all') =>
      request<PendingChangeDTO[]>(`/changes${toQuery({ status })}`),
    accept: (id: number) => request<PendingChangeDTO>(`/changes/${id}/accept`, { method: 'POST' }),
    reject: (id: number) => request<PendingChangeDTO>(`/changes/${id}/reject`, { method: 'POST' }),
    acceptAll: (ids?: number[]) =>
      request<PendingChangeDTO[]>('/changes/accept-all', {
        method: 'POST',
        body: JSON.stringify({ ids: ids ?? null }),
      }),
    undo: (id: number) => request<PendingChangeDTO>(`/changes/${id}/undo`, { method: 'POST' }),
  },
  uploads: {
    /** multipart 上传，无法走 JSON 封装的 request()，单独 fetch 但保持同样的错误约定 */
    create: async (file: File): Promise<UploadDTO> => {
      const form = new FormData()
      form.append('file', file)
      const res = await fetch('/api/uploads', { method: 'POST', body: form })
      if (!res.ok) {
        let detail = `HTTP ${res.status}`
        try {
          const body = (await res.json()) as { detail?: unknown }
          if (typeof body.detail === 'string') detail = body.detail
        } catch {
          // 保持默认 detail
        }
        throw new ApiError(res.status, detail)
      }
      return (await res.json()) as UploadDTO
    },
    /** 图片回显地址（<img src> 直接用） */
    url: (id: number) => `/api/uploads/${id}`,
  },
}
