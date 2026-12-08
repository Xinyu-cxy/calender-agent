/**
 * 全局 UI 状态（Zustand）。
 *
 * 分工原则：这里只放「纯 UI 状态」（当前视图、选中日期、弹窗）；
 * 服务器数据（日程/待办/分类）一律走 TanStack Query 缓存，不进这个 store。
 * 2026-12-05 用户反馈：移除顶部分类筛选（hiddenCategoryIds）。
 */
import { create } from 'zustand'
import { addDays, addMonths, format } from 'date-fns'
import { parseDateOnly } from '../api/datetime'

export type ViewType = 'day' | 'week' | 'month'

export interface DialogState {
  mode: 'create' | 'edit'
  eventId?: number
  /** create 模式预填的起止时间（datetime-local 值 'yyyy-MM-ddTHH:mm'） */
  defaultStart?: string
  defaultEnd?: string
  /** 从 Todo 拖入日历时的预填标题 */
  presetTitle?: string
}

interface UiState {
  view: ViewType
  currentDate: string // 'yyyy-MM-dd'，用字符串保持 store 可序列化
  dialog: DialogState | null
  /** 新建待办弹窗（第八轮：与「新建日程」同规格，替代头部内联表单） */
  todoDialog: boolean
  setView: (view: ViewType) => void
  setCurrentDate: (date: Date | string) => void
  navigate: (delta: 1 | -1) => void
  goToday: () => void
  openCreateDialog: (preset?: Omit<DialogState, 'mode'>) => void
  openEditDialog: (eventId: number) => void
  closeDialog: () => void
  openTodoDialog: () => void
  closeTodoDialog: () => void
}

export const useUiStore = create<UiState>()((set, get) => ({
  view: 'week',
  currentDate: format(new Date(), 'yyyy-MM-dd'),
  dialog: null,
  todoDialog: false,

  setView: (view) => set({ view }),
  setCurrentDate: (date) =>
    set({ currentDate: typeof date === 'string' ? date : format(date, 'yyyy-MM-dd') }),
  navigate: (delta) => {
    const { view, currentDate } = get()
    const base = parseDateOnly(currentDate)
    // 日视图步进 1 天、周视图 7 天、月视图 1 个月
    const next =
      view === 'month' ? addMonths(base, delta) : addDays(base, delta * (view === 'week' ? 7 : 1))
    set({ currentDate: format(next, 'yyyy-MM-dd') })
  },
  goToday: () => set({ currentDate: format(new Date(), 'yyyy-MM-dd') }),
  openCreateDialog: (preset = {}) => set({ dialog: { mode: 'create', ...preset } }),
  openEditDialog: (eventId) => set({ dialog: { mode: 'edit', eventId } }),
  closeDialog: () => set({ dialog: null }),
  openTodoDialog: () => set({ todoDialog: true }),
  closeTodoDialog: () => set({ todoDialog: false }),
}))
