/**
 * 变更的人类可读描述（纯函数 + 单测 format.test.ts）。
 * 变更卡片与日历预览块共用：标题文案、字段级 Diff、预览块定位区间。
 */
import type { PendingChangeDTO } from '../../api/types'

function fmtHM(iso: string): string {
  const d = new Date(iso)
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
}

function fmtDay(iso: string): string {
  const d = new Date(iso)
  return `${d.getMonth() + 1}/${d.getDate()}`
}

function fmtDateTime(iso: string): string {
  return `${fmtDay(iso)} ${fmtHM(iso)}`
}

/** '12/8 16:00–17:00'；跨天时结束侧带日期：'12/8 23:00–12/9 01:00' */
export function fmtRange(startIso: string, endIso: string): string {
  const s = new Date(startIso)
  const e = new Date(endIso)
  const endPart =
    s.toDateString() === e.toDateString() ? fmtHM(endIso) : `${fmtDay(endIso)} ${fmtHM(endIso)}`
  return `${fmtDay(startIso)} ${fmtHM(startIso)}–${endPart}`
}

/** 一行标题：新建日程「会议」 / 修改日程「评审」 / 删除待办「买牛奶」 / 新建课表 / 更新学习偏好 */
export function describeChange(c: PendingChangeDTO): string {
  if (c.entity_type === 'series') {
    const name = c.payload.series_name ?? '课表'
    const n = c.payload.instance_count ?? c.preview_events?.length ?? 0
    return `新建课表「${name}」（共 ${n} 节课）`
  }
  if (c.entity_type === 'preference') {
    return '更新学习偏好'
  }
  if (c.entity_type === 'category') {
    const name = c.payload.name ?? ''
    return c.operation === 'create'
      ? `新建分类「${name}」`
      : `修改分类「${c.entity_snapshot?.name ?? name}」`
  }
  const entityZh = c.entity_type === 'event' ? '日程' : '待办'
  const opZh = c.operation === 'create' ? '新建' : c.operation === 'update' ? '修改' : '删除'
  // create 的标题在 payload；update/delete 的标题在目标快照
  const title = (c.operation === 'create' ? c.payload.title : c.entity_snapshot?.title) ?? ''
  return `${opZh}${entityZh}「${title}」`
}

export interface DiffLine {
  label: string
  before?: string
  after?: string
}

/** 偏好字段的中文名（Diff 行标签） */
const PREF_LABELS: Record<string, string> = {
  sleep_start: '最晚学习',
  sleep_end: '最早学习',
  daily_max_minutes: '每日上限(分)',
  weekend_max_minutes: '周末上限(分)',
  block_min_minutes: '块最短(分)',
  block_max_minutes: '块最长(分)',
  busy_windows: '固定占用',
  notes: '备注',
}

function fmtPrefValue(key: string, v: unknown): string {
  if (v === null || v === undefined) return '—'
  if (key === 'busy_windows' && Array.isArray(v)) {
    if (v.length === 0) return '无'
    return v
      .map((w) => {
        const win = w as { start?: string; end?: string; label?: string }
        return `${win.start ?? '?'}-${win.end ?? '?'}${win.label ? `(${win.label})` : ''}`
      })
      .join('、')
  }
  return String(v)
}

/** update 类变更的字段级 Diff（before → after）；series 显示学期范围；preference 显示偏好变化。 */
export function diffLines(c: PendingChangeDTO): DiffLine[] {
  if (c.entity_type === 'series') {
    const p = c.payload
    const lines: DiffLine[] = []
    if (p.term_start && p.term_end) {
      lines.push({ label: '学期', after: `${p.term_start} ~ ${p.term_end}` })
    }
    return lines
  }
  if (c.entity_type === 'category') {
    if (c.operation !== 'update') return []
    const lines: DiffLine[] = []
    const s = (c.entity_snapshot ?? {}) as Record<string, unknown>
    if (c.payload.name && c.payload.name !== s.name) {
      lines.push({ label: '名称', before: String(s.name ?? ''), after: c.payload.name })
    }
    if (c.payload.color && c.payload.color !== s.color) {
      lines.push({ label: '颜色', before: String(s.color ?? ''), after: c.payload.color })
    }
    return lines
  }
  if (c.entity_type === 'preference') {
    const lines: DiffLine[] = []
    const snap = (c.entity_snapshot ?? {}) as Record<string, unknown>
    for (const key of Object.keys(PREF_LABELS)) {
      const after = (c.payload as Record<string, unknown>)[key]
      if (after === undefined) continue
      const before = snap[key]
      const beforeText = fmtPrefValue(key, before)
      const afterText = fmtPrefValue(key, after)
      if (beforeText !== afterText) {
        lines.push({ label: PREF_LABELS[key], before: beforeText, after: afterText })
      }
    }
    return lines
  }
  if (c.operation !== 'update') return []
  const p = c.payload
  const s = c.entity_snapshot
  if (!s) return []
  const lines: DiffLine[] = []

  if (p.title != null && p.title !== s.title) {
    lines.push({ label: '标题', before: s.title, after: p.title })
  }
  if (c.entity_type === 'event' && (p.start_at != null || p.end_at != null) && s.start_at && s.end_at) {
    const before = fmtRange(s.start_at, s.end_at)
    const after = fmtRange(p.start_at ?? s.start_at, p.end_at ?? s.end_at)
    if (before !== after) lines.push({ label: '时间', before, after })
  }
  if (p.location != null && p.location !== s.location) {
    lines.push({ label: '地点', before: s.location || '—', after: p.location || '—' })
  }
  if (p.due_at !== undefined && p.due_at !== s.due_at) {
    lines.push({
      label: '截止',
      before: s.due_at ? fmtDateTime(s.due_at) : '—',
      after: p.due_at ? fmtDateTime(p.due_at) : '—',
    })
  }
  if (p.estimate_minutes != null && p.estimate_minutes !== s.estimate_minutes) {
    lines.push({
      label: '预估',
      before: s.estimate_minutes != null ? `${s.estimate_minutes} 分钟` : '—',
      after: `${p.estimate_minutes} 分钟`,
    })
  }
  if (p.status != null && p.status !== s.status) {
    const zh = (v?: string) => (v === 'done' ? '已完成' : v === 'pending' ? '待办' : (v ?? '—'))
    lines.push({ label: '状态', before: zh(s.status), after: zh(p.status) })
  }
  return lines
}

/** 一批变更的聚合描述（只写数量不写标题，用户要求）：「新建 3 日程，删除 1 待办」 */
export function summarizeChangeBatch(list: PendingChangeDTO[]): string {
  const counts = new Map<string, { op: string; entity: string; n: number }>()
  for (const c of list) {
    const entity =
      c.entity_type === 'todo' ? '待办' : c.entity_type === 'preference' ? '偏好' : '日程'
    const op = c.operation === 'create' ? '新建' : c.operation === 'delete' ? '删除' : '修改'
    // 课表批量按实例数计（"新建 66 日程"比"新建 1 日程"更真实）
    let n = 1
    if (c.entity_type === 'series') {
      n = c.payload.instance_count ?? c.preview_events?.length ?? 1
    }
    const key = `${op}${entity}`
    const prev = counts.get(key)
    counts.set(key, { op, entity, n: (prev?.n ?? 0) + n })
  }
  return Array.from(counts.values())
    .map(({ op, entity, n }) => `${op} ${n} ${entity}`)
    .join('，')
}

/** 只保留最近一条产生变更的用户消息；旧记录无消息关联时兼容显示整组。 */
export function mostRecentMessageChanges(list: PendingChangeDTO[]): PendingChangeDTO[] {
  const latestMessageId = list.reduce(
    (latest, change) => Math.max(latest, change.source_message_id ?? 0),
    0,
  )
  return latestMessageId === 0
    ? list
    : list.filter((change) => change.source_message_id === latestMessageId)
}

/** 当前对话未确认的变更；新对话不继承旧对话的待确认列表。 */
export function pendingChangesForConversation(
  list: PendingChangeDTO[],
  conversationId: number | null,
): PendingChangeDTO[] {
  if (conversationId == null) return []
  return list.filter(
    (change) => change.status === 'pending' && change.conversation_id === conversationId,
  )
}

/** 预览块在时间轴上的定位区间：create/update 用 payload 优先，delete 用快照。 */
export function ghostRange(c: PendingChangeDTO): { start: Date; end: Date } | null {
  const startIso = c.payload.start_at ?? c.entity_snapshot?.start_at
  const endIso = c.payload.end_at ?? c.entity_snapshot?.end_at
  if (!startIso || !endIso) return null
  const start = new Date(startIso)
  const end = new Date(endIso)
  if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null
  return { start, end }
}
