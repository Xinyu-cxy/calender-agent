/** 待办数据的 TanStack Query hooks（设计同 calendar/hooks.ts）。 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { TodoCreatePayload, TodoUpdatePayload } from '../../api/types'

export function useTodos() {
  return useQuery({ queryKey: ['todos'], queryFn: () => api.todos.list() })
}

function useInvalidateTodos() {
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: ['todos'] })
  }
}

export function useCreateTodo() {
  const invalidate = useInvalidateTodos()
  return useMutation({
    mutationFn: (payload: TodoCreatePayload) => api.todos.create(payload),
    onSuccess: invalidate,
  })
}

export function useUpdateTodo() {
  const invalidate = useInvalidateTodos()
  return useMutation({
    mutationFn: ({ id, patch }: { id: number; patch: TodoUpdatePayload }) =>
      api.todos.update(id, patch),
    onSuccess: invalidate,
  })
}

export function useDeleteTodo() {
  const invalidate = useInvalidateTodos()
  return useMutation({
    mutationFn: (id: number) => api.todos.delete(id),
    onSuccess: invalidate,
  })
}
