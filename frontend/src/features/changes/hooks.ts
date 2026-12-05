/** 待确认变更的 TanStack Query hooks。
 *  任何变更操作成功后同时失效 changes/events/todos 三类缓存：
 *  接受一条变更会同时影响「变更卡片、日历预览块、真实日程」三处 UI。 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'

export function useChanges() {
  return useQuery({ queryKey: ['changes'], queryFn: () => api.changes.list('all') })
}

function useInvalidateAfterChange() {
  const qc = useQueryClient()
  return () => {
    void qc.invalidateQueries({ queryKey: ['changes'] })
    void qc.invalidateQueries({ queryKey: ['events'] })
    void qc.invalidateQueries({ queryKey: ['todos'] })
  }
}

export function useAcceptChange() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({ mutationFn: (id: number) => api.changes.accept(id), onSuccess: invalidate })
}

export function useRejectChange() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({ mutationFn: (id: number) => api.changes.reject(id), onSuccess: invalidate })
}

export function useAcceptAllChanges() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({
    mutationFn: (ids?: number[]) => api.changes.acceptAll(ids),
    onSuccess: invalidate,
  })
}

export function useUndoChange() {
  const invalidate = useInvalidateAfterChange()
  return useMutation({ mutationFn: (id: number) => api.changes.undo(id), onSuccess: invalidate })
}
