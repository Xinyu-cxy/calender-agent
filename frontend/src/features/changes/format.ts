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

/** 一行标题：新建日程「会议」 / 修改日程「评审」 / 删除待办「买牛奶」 / 新建课表「…」（共 N 节） */
export function describeChange(c: PendingChangeDTO): string {
  if (c.entity_type === 'series') {
    const name = c.payload.series_name ?? '课表'
    const n = c.payload.instance_count ?? c.preview_events?.length ?? 0
    return `新建课表「${name}」（共 ${n} 节课）`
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

/** update 类变更的字段级 Diff（before → after）；series 显示学期范围。 */
export function diffLines(c: PendingChangeDTO): DiffLine[] {
  if (c.entity_type === 'series') {
    const p = c.payload
    const lines: DiffLine[] = []
    if (p.term_start && p.term_end) {
      lines.push({ label: '学期', after: `${p.term_start} ~ ${p.term_end}` })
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
