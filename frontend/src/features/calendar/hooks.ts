/**
 * 日历数据的 TanStack Query hooks。
 *
 * 缓存设计：queryKey 带时间范围（['events', startIso, endIso]），
 * 不同视图/翻页各是一份缓存；任何写操作成功后统一失效 ['events'] 前缀，
 * 所有打开的视图自动刷新——这就是「服务器状态交给 Query 管」的含义。
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { toApiDateTime } from '../../api/datetime'
import type { CategoryCreatePayload, EventCreatePayload, EventUpdatePayload } from '../../api/types'

export function useCategories() {
  return useQuery({ queryKey: ['categories'], queryFn: () => api.categories.list() })
}

export function useCreateCategory() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (payload: CategoryCreatePayload) => api.categories.create(payload),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['categories'] })
    },
  })
}

export function useEventsInRange(start: Date, end: Date) {
  const startIso = toApiDateTime(start)
  const endIso = toApiDateTime(end)
  return useQuery({
    queryKey: ['events', startIso, endIso],
    queryFn: () => api.events.list({ start: startIso, end: endIso }),
  })
}

export function useEvent(eventId: number | null) {
  return useQuery({
    queryKey: ['event', eventId],
    queryFn: () => api.events.get(eventId ?? 0),
    enabled: eventId !== null,
  })
}

function useInvalidateEvents() {
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: ['events'] })
    void qc.invalidateQueries({ queryKey: ['event'] })
  }
}

export function useCreateEvent() {
  const invalidate = useInvalidateEvents()
  return useMutation({
    mutationFn: (payload: EventCreatePayload) => api.events.create(payload),
    onSuccess: invalidate,
  })
}

export function useUpdateEvent() {
  const invalidate = useInvalidateEvents()
  return useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: EventUpdatePayload }) =>
      api.events.update(id, patch),
    onSuccess: invalidate,
  })
}

export function useDeleteEvent() {
  const invalidate = useInvalidateEvents()
  return useMutation({
    mutationFn: (id: number) => api.events.delete(id),
    onSuccess: invalidate,
  })
}
