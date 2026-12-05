/**
 * 时间格式转换工具。
 *
 * 全项目约定（docs/architecture.md 第 5 节决策 4）：naive 本地「墙上时间」。
 * - 后端存取：'yyyy-MM-ddTHH:mm:ss'（无时区后缀）
 * - <input type="datetime-local">：'yyyy-MM-ddTHH:mm'
 * - JS Date：ES 规范规定无时区后缀的 date-time 字符串按「本地时间」解析，
 *   所以 new Date(iso) 直接可用，不会发生 UTC 偏移。
 */

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

/** Date -> 后端 API 格式 'yyyy-MM-ddTHH:mm:ss' */
export function toApiDateTime(d: Date): string {
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`
  )
}

/** Date -> datetime-local 控件值 'yyyy-MM-ddTHH:mm' */
export function toInputValue(d: Date): string {
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}`
  )
}

/** 后端 ISO 字符串 -> Date（按本地时间解析） */
export function apiToLocal(iso: string): Date {
  return new Date(iso)
}

/** datetime-local 控件值 -> Date */
export function inputValueToDate(value: string): Date {
  return new Date(value)
}

/** 'yyyy-MM-dd' -> 当天 00:00 的 Date（显式拼时间后缀，确保按本地解析） */
export function parseDateOnly(value: string): Date {
  return new Date(`${value}T00:00:00`)
}
