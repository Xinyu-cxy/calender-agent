/**
 * Copilot 与后端的流式接口封装。
 *
 * 为什么不用浏览器原生 EventSource？它只支持 GET，而我们要 POST JSON body
 * （message / conversation_id）。所以用 fetch + ReadableStream 手动读流，
 * 配合 sse.ts 的解析器还原事件序列——这也是各家 AI 产品网页端的通用做法。
 */
import { createSSEParser } from './sse'
import type { SSEEvent } from './sse'

export interface ChatStreamPayload {
  conversation_id: number | null
  message: string
  /** 自动模式：AI 提议的变更由系统立即接受（仍可撤销），默认 false（确认模式） */
  auto_mode: boolean
  /** 附带的已上传图片 id（先经 api.uploads.create 上传） */
  image_ids: number[] | null
}

export async function streamChat(
  payload: ChatStreamPayload,
  onEvent: (event: SSEEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  })
  if (!res.ok || !res.body) {
    throw new Error(`对话接口请求失败：HTTP ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = createSSEParser()

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    // stream:true 让 decoder 暂存被截断的多字节字符（中文 UTF-8 占 3 字节，
    // 网络分块可能把一个汉字从中间切开）
    for (const event of parser.feed(decoder.decode(value, { stream: true }))) {
      onEvent(event)
    }
  }
}
