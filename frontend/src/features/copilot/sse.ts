/**
 * SSE (Server-Sent Events) 流解析器 —— 纯函数，配套单测 sse.test.ts。
 *
 * SSE 报文约定（与后端 agent/loop.py 的 _sse() 一致）：
 *     event: <事件名>\ndata: <json>\n\n      （报文之间以空行分隔）
 *
 * 网络分块的边界是任意的（一个 chunk 可能包含半条报文，也可能包含好几条），
 * 所以解析器内部维护 buffer：喂进多少字节就消化多少，完整报文吐出，
 * 不完整的尾巴留在 buffer 里等下一个 chunk。
 */
export interface SSEEvent {
  event: string
  data: unknown
}

export interface SSEParser {
  /** 喂入一段网络 chunk，返回其中包含的所有完整事件 */
  feed(chunk: string): SSEEvent[]
}

export function createSSEParser(): SSEParser {
  let buffer = ''
  return {
    feed(chunk: string): SSEEvent[] {
      buffer += chunk
      const events: SSEEvent[] = []
      let idx: number
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const raw = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        let event = 'message'
        let data = ''
        for (const line of raw.split('\n')) {
          if (line.startsWith('event: ')) event = line.slice('event: '.length)
          else if (line.startsWith('data: ')) data += line.slice('data: '.length)
        }
        if (!data) continue
        try {
          events.push({ event, data: JSON.parse(data) })
        } catch {
          // 非法 data 帧直接忽略：宁可丢一条也不让整条流崩掉
        }
      }
      return events
    },
  }
}
