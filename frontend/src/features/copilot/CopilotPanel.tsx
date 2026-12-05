/**
 * AI Copilot 侧边栏（阶段 3）。
 *
 * - POST /api/chat SSE 流式对话：文本逐字渲染 + 工具调用状态 chip；
 * - conversation_id 存 localStorage，刷新页面自动加载历史转录；
 * - 聊天消息用组件本地 state 管理而不进 TanStack Query：
 *   流式追加不符合「请求-响应缓存」模型，且会话数据只有本组件消费。
 */
import { useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { api } from '../../api/client'
import { streamChat } from './api'
import type { ChatItem } from './history'
import { TOOL_LABELS, historyToItems } from './history'

const CONV_KEY = 'planner.conversationId'

function loadConvId(): number | null {
  const raw = localStorage.getItem(CONV_KEY)
  if (!raw) return null
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

export function CopilotPanel() {
  const [conversationId, setConversationId] = useState<number | null>(loadConvId)
  const [items, setItems] = useState<ChatItem[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  // 标记「会话 id 来自正在进行的流」：此时消息已在本地 state 里，跳过历史加载，
  // 否则会用中途的数据库转录覆盖正在流式渲染的画面
  const liveConvRef = useRef(false)

  // 会话切换时加载历史（刷新页面恢复上次会话）
  useEffect(() => {
    if (conversationId === null) {
      setItems([])
      return
    }
    if (liveConvRef.current) {
      liveConvRef.current = false
      return
    }
    let cancelled = false
    api.chat
      .messages(conversationId)
      .then((msgs) => {
        if (!cancelled) setItems(historyToItems(msgs))
      })
      .catch(() => {
        if (cancelled) return
        // 会话已不存在：清掉本地记录，回到新对话状态
        localStorage.removeItem(CONV_KEY)
        setConversationId(null)
      })
    return () => {
      cancelled = true
    }
  }, [conversationId])

  // 新内容出现时滚动到底部
  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [items])

  function handleConversationEvent(id: number) {
    if (Number.isFinite(id) && id > 0) {
      liveConvRef.current = true
      localStorage.setItem(CONV_KEY, String(id))
      setConversationId(id)
    }
  }

  function handleNewConversation() {
    if (busy) return
    localStorage.removeItem(CONV_KEY)
    setConversationId(null)
    setItems([])
  }

  async function handleSend(e?: FormEvent) {
    e?.preventDefault()
    const text = input.trim()
    if (!text || busy) return
    setInput('')
    setBusy(true)
    setItems((prev) => [...prev, { kind: 'user', text }])

    try {
      await streamChat({ conversation_id: conversationId, message: text }, (ev) => {
        const data = ev.data as Record<string, unknown>
        switch (ev.event) {
          case 'conversation':
            handleConversationEvent(Number(data.conversation_id))
            break
          case 'message_delta': {
            // 文本增量：追加到末尾的流式气泡；若末尾不是（比如刚插入了工具 chip），
            // 则开一个新气泡——工具调用前后的文字自然分段
            const piece = String(data.text ?? '')
            setItems((prev) => {
              const next = [...prev]
              const last = next[next.length - 1]
              if (last && last.kind === 'assistant' && last.streaming) {
                next[next.length - 1] = { ...last, text: last.text + piece }
              } else {
                next.push({ kind: 'assistant', text: piece, streaming: true })
              }
              return next
            })
            break
          }
          case 'tool_call': {
            const status = data.status as 'start' | 'end'
            const name = String(data.tool ?? '工具')
            setItems((prev) => {
              const next = [...prev]
              if (status === 'start') {
                next.push({ kind: 'tool', name, status: 'start' })
              } else {
                // 找到最近一个同名 start chip，标记完成并附上摘要
                for (let i = next.length - 1; i >= 0; i--) {
                  const it = next[i]
                  if (it.kind === 'tool' && it.name === name && it.status === 'start') {
                    next[i] = {
                      ...it,
                      status: 'end',
                      summary: data.summary != null ? String(data.summary) : undefined,
                    }
                    break
                  }
                }
              }
              return next
            })
            break
          }
          case 'error':
            setItems((prev) => [
              ...prev,
              { kind: 'error', text: String(data.message ?? '未知错误') },
            ])
            break
          default:
            break // done 等事件暂无额外 UI 处理
        }
      })
    } catch (err) {
      const message = err instanceof Error ? err.message : '网络错误，请确认后端已启动'
      setItems((prev) => [...prev, { kind: 'error', text: message }])
    } finally {
      // 收尾：所有流式气泡定格
      setItems((prev) =>
        prev.map((it) =>
          it.kind === 'assistant' && it.streaming ? { ...it, streaming: false } : it,
        ),
      )
      setBusy(false)
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      void handleSend()
    }
  }

  return (
    <section className="copilot-panel">
      <header className="copilot-head">
        <h2>🤖 AI Copilot</h2>
        <button type="button" className="btn btn--mini" onClick={handleNewConversation} disabled={busy}>
          新对话
        </button>
      </header>

      <div className="copilot-messages" ref={listRef}>
        {items.length === 0 && (
          <p className="copilot-hint">
            问我「明天有什么安排？」「我的待办有哪些？」
            <br />
            当前支持查询；创建/修改日程将在阶段 4 上线（带预览确认）。
          </p>
        )}
        {items.map((item, i) => {
          switch (item.kind) {
            case 'user':
              return (
                <div key={i} className="msg msg--user">
                  {item.text}
                </div>
              )
            case 'assistant':
              return (
                <div key={i} className="msg msg--assistant">
                  {item.text}
                  {item.streaming && <span className="msg-cursor">▍</span>}
                </div>
              )
            case 'tool':
              return (
                <div
                  key={i}
                  className={`msg msg--tool${item.status === 'start' ? ' msg--tool-active' : ''}`}
                >
                  {item.status === 'start'
                    ? `🔧 正在${TOOL_LABELS[item.name] ?? item.name}…`
                    : `✓ ${TOOL_LABELS[item.name] ?? item.name}${item.summary ? ` · ${item.summary}` : ''}`}
                </div>
              )
            case 'error':
              return (
                <div key={i} className="msg msg--error">
                  ⚠️ {item.text}
                </div>
              )
            default:
              return null
          }
        })}
      </div>

      <form className="copilot-input" onSubmit={handleSend}>
        <textarea
          rows={2}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="输入消息，Enter 发送 / Shift+Enter 换行"
          maxLength={4000}
          aria-label="给 AI 助手发消息"
        />
        <button type="submit" className="btn btn--primary" disabled={busy || !input.trim()}>
          {busy ? '思考中…' : '发送'}
        </button>
      </form>
    </section>
  )
}
