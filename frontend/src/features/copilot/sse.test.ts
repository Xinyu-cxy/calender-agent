/** SSE 解析器单测：完整报文 / 多报文 / 跨块拆分 / 坏数据。 */
import { describe, expect, it } from 'vitest'
import { createSSEParser } from './sse'

describe('createSSEParser', () => {
  it('解析一条完整报文', () => {
    const p = createSSEParser()
    const events = p.feed('event: message_delta\ndata: {"text":"你好"}\n\n')
    expect(events).toEqual([{ event: 'message_delta', data: { text: '你好' } }])
  })

  it('一个 chunk 含多条报文', () => {
    const p = createSSEParser()
    const events = p.feed('event: a\ndata: {"n":1}\n\nevent: b\ndata: {"n":2}\n\n')
    expect(events.map((e) => e.event)).toEqual(['a', 'b'])
    expect(events[1].data).toEqual({ n: 2 })
  })

  it('报文被网络分块拆开时正确拼接', () => {
    const p = createSSEParser()
    expect(p.feed('event: tool_')).toEqual([])
    expect(p.feed('call\ndata: {"stat')).toEqual([])
    const events = p.feed('us":"start"}\n\n')
    expect(events).toEqual([{ event: 'tool_call', data: { status: 'start' } }])
  })

  it('非法 JSON 的 data 帧被跳过，不影响后续报文', () => {
    const p = createSSEParser()
    const events = p.feed('event: x\ndata: {broken\n\nevent: y\ndata: {"ok":true}\n\n')
    expect(events).toEqual([{ event: 'y', data: { ok: true } }])
  })

  it('不完整尾帧留在 buffer，不产出事件', () => {
    const p = createSSEParser()
    expect(p.feed('event: done\ndata: {"a":1}')).toEqual([])
    expect(p.feed('\n\n')).toEqual([{ event: 'done', data: { a: 1 } }])
  })
})
