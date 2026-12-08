/** 待确认变更的 TanStack Query hooks。
 *  任何变更操作成功后同时失效 changes/events/todos 三类缓存：
 *  接受一条变更会同时影响「变更卡片、日历预览块、真实日程」三处 UI。 */
import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { PendingChangeDTO } from '../../api/types'

const CHANGE_ACTION_MUTATION_KEY = ['change-action'] as const

export function useChanges() {
  return useQuery({ queryKey: ['changes'], queryFn: () => api.changes.list('all') })
}

export function useIsChangeActionPending() {
  return useIsMutating({ mutationKey: CHANGE_ACTION_MUTATION_KEY }) > 0
}

function useInvalidateAfterChange() {
  const qc = useQueryClient()
  return async () => {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['changes'] }),
      qc.invalidateQueries({ queryKey: ['events'] }),
      qc.invalidateQueries({ queryKey: ['todos'] }),
    ])
  }
}

export function useAcceptChange() {
  const qc = useQueryClient()
  const invalidate = useInvalidateAfterChange()
  return useMutation({
    mutationKey: CHANGE_ACTION_MUTATION_KEY,
    mutationFn: (id: number) => api.changes.accept(id),
    onMutate: async (id) => {
      await qc.cancelQueries({ queryKey: ['changes'] })
      const previous = qc.getQueryData<PendingChangeDTO[]>(['changes'])
      qc.setQueryData<PendingChangeDTO[]>(['changes'], (current) =>
        current?.map((change) => (change.id === id ? { ...change, status: 'accepted' } : change)),
      )
      return { previous }
    },
    onError: (_error, id, context) => {
      qc.setQueryData<PendingChangeDTO[]>(['changes'], (current) =>
        current?.map((change) => (change.id === id ? { ...change, status: 'pending' } : change)) ??
          context?.previous,
      )
    },
    onSettled: invalidate,
  })
}

export function useRejectChange() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({
    mutationKey: CHANGE_ACTION_MUTATION_KEY,
    mutationFn: (id: number) => api.changes.reject(id),
    onSettled: invalidate,
  })
}

export function useAcceptAllChanges() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({
    mutationKey: CHANGE_ACTION_MUTATION_KEY,
    mutationFn: (ids?: number[]) => api.changes.acceptAll(ids),
    onSettled: invalidate,
  })
}

export function useUndoChange() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({ mutationFn: (id: number) => api.changes.undo(id), onSuccess: invalidate })
}
