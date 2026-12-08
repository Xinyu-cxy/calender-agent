/**
 * AI Copilot 侧边栏（阶段 3）。
 *
 * - POST /api/chat SSE 流式对话：文本逐字渲染 + 工具调用状态 chip；
 * - conversation_id 存 localStorage，刷新页面自动加载历史转录；
 * - 聊天消息用组件本地 state 管理而不进 TanStack Query：
 *   流式追加不符合「请求-响应缓存」模型，且会话数据只有本组件消费。
 */
import { useEffect, useRef, useState } from 'react'
import type { ChangeEvent, FormEvent, KeyboardEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { UploadDTO } from '../../api/types'
import { ChangeCards } from '../changes/ChangeCards'
import { streamChat } from './api'
import type { ChatItem } from './history'
import { TOOL_LABELS, historyToItems } from './history'

const CONV_KEY = 'planner.conversationId'
const AUTO_MODE_KEY = 'planner.autoMode'

function loadConvId(): number | null {
  const raw = localStorage.getItem(CONV_KEY)
  if (!raw) return null
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

export function CopilotPanel() {
  const queryClient = useQueryClient()
  const [conversationId, setConversationId] = useState<number | null>(loadConvId)
  const [items, setItems] = useState<ChatItem[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  // 图片附件：选择后立即上传（拿到 upload id），随下一条消息发送
  const [attachments, setAttachments] = useState<UploadDTO[]>([])
  const [uploading, setUploading] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)
  // 自动模式：AI 提议的变更由系统立即接受（仍走 PendingChange，可撤销）。
  // 默认关闭，选择持久化到 localStorage
  const [autoMode, setAutoMode] = useState<boolean>(() => localStorage.getItem(AUTO_MODE_KEY) === '1')
  const listRef = useRef<HTMLDivElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  // 标记「会话 id 来自正在进行的流」：此时消息已在本地 state 里，跳过历史加载，
  // 否则会用中途的数据库转录覆盖正在流式渲染的画面
  const liveConvRef = useRef(false)

  // 会话切换时加载历史（刷新页面恢复上次会话）。
  // 注意不在 effect 里同步 setState（React 反模式，会级联渲染）：
  // 「新对话」的清空在 handleNewConversation 事件里做，这里只负责异步加载。
  useEffect(() => {
    if (conversationId === null) return
    if (liveConvRef.current) {
      liveConvRef.current = false // 会话 id 来自正在进行的流：消息已在本地，跳过历史加载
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
        // 会话已不存在：清掉本地记录，回到新对话状态（异步回调里 setState 是安全的）
        localStorage.removeItem(CONV_KEY)
        setItems([])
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

  function handleAutoToggle(e: ChangeEvent<HTMLInputElement>) {
    const on = e.target.checked
    setAutoMode(on)
    localStorage.setItem(AUTO_MODE_KEY, on ? '1' : '0')
  }

  /** 选择图片后立即上传（拿 upload id），缩略图挂到输入框上方待发送 */
  async function handleFiles(e: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files ?? [])
    e.target.value = '' // 清空以允许再次选择同一文件
    if (files.length === 0) return
    setUploading(true)
    try {
      const uploaded: UploadDTO[] = []
      for (const f of files.slice(0, 3)) {
        // 串行上传，避免并发触发后端 SQLite 写锁竞争
        uploaded.push(await api.uploads.create(f))
      }
      setAttachments((prev) => [...prev, ...uploaded])
    } catch (err) {
      const message = err instanceof Error ? err.message : '图片上传失败'
      setItems((prev) => [...prev, { kind: 'error', text: message }])
    } finally {
      setUploading(false)
    }
  }

  function handleSend(e?: FormEvent) {
    e?.preventDefault()
    const text = input.trim()
    if (!text || busy || uploading) return
    const atts = attachments
    setInput('')
    setAttachments([])
    if (textareaRef.current) textareaRef.current.style.height = 'auto'
    void submitMessage(text, atts)
  }

  /** 单行起、随内容自动长高（上限 140px），还原参考图的输入条形态 */
  function handleInputChange(e: ChangeEvent<HTMLTextAreaElement>) {
    setInput(e.target.value)
    const el = e.target
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`
  }

  /** 发送一条消息（输入框提交与澄清选项点击共用）；atts 为已上传的附件（图片/PDF） */
  async function submitMessage(text: string, atts?: UploadDTO[]) {
    if (!text.trim() || busy) return
    const imageIds = atts?.filter((a) => a.content_type.startsWith('image/')).map((a) => a.id)
    const files = atts
      ?.filter((a) => !a.content_type.startsWith('image/'))
      .map((a) => ({ id: a.id, filename: a.filename }))
    setBusy(true)
    setItems((prev) => [
      ...prev,
      {
        kind: 'user',
        text,
        imageIds: imageIds && imageIds.length > 0 ? imageIds : undefined,
        files: files && files.length > 0 ? files : undefined,
      },
    ])

    try {
      await streamChat(
        {
          conversation_id: conversationId,
          message: text,
          auto_mode: autoMode,
          // 附件通道对图片/PDF 通用（后端按 content_type 引导模型选 analyze_image/analyze_document）
          image_ids: atts && atts.length > 0 ? atts.map((a) => a.id) : null,
        },
        (ev) => {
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
                const last = next[next.length - 1]
                if (last?.kind === 'assistant' && last.streaming) {
                  const text = last.text.trimEnd()
                  if (text) next[next.length - 1] = { ...last, text, streaming: false }
                  else next.pop()
                }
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
          case 'changes_proposed':
            // Agent 生成了新的变更提议：立即刷新变更卡片与日历预览块
            void queryClient.invalidateQueries({ queryKey: ['changes'] })
            break
          case 'ask_user':
            // 澄清问题：渲染成可点选的选项卡片（点选项 = 发送该文本为下一条消息）
            setItems((prev) => [
              ...prev,
              {
                kind: 'ask',
                question: String(data.question ?? ''),
                options: Array.isArray(data.options) ? data.options.map(String) : [],
              },
            ])
            break
          case 'changes_applied': {
            // 自动模式：变更已被系统直接应用——刷新三处数据源，并在聊天流里提示可撤销
            void queryClient.invalidateQueries({ queryKey: ['changes'] })
            void queryClient.invalidateQueries({ queryKey: ['events'] })
            void queryClient.invalidateQueries({ queryKey: ['todos'] })
            const count = Number(data.count ?? 0)
            const summary =
              typeof data.summary === 'string'
                ? data.summary
                : `${count} 条变更已生效（可在变更卡片撤销）`
            setItems((prev) => [
              ...prev,
              {
                kind: 'tool',
                name: 'auto_apply',
                status: 'end',
                summary,
              },
            ])
            break
          }
          case 'changes_resolved': {
            void queryClient.invalidateQueries({ queryKey: ['changes'] })
            void queryClient.invalidateQueries({ queryKey: ['events'] })
            void queryClient.invalidateQueries({ queryKey: ['todos'] })
            const tool = String(data.tool ?? '')
            const summary = String(data.summary ?? '')
            setItems((prev) => {
              const next = [...prev]
              for (let i = next.length - 1; i >= 0; i--) {
                const item = next[i]
                if (item.kind === 'tool' && item.name === tool && item.status === 'end') {
                  next[i] = { ...item, summary }
                  break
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
        <label
          className="auto-toggle"
          title="自动模式：AI 提议的变更直接生效，无需手动确认（仍可撤销）"
        >
          自动
          <input type="checkbox" checked={autoMode} onChange={handleAutoToggle} disabled={busy} />
        </label>
        <div className="copilot-head-actions">
          {/* 与「今天」按钮同规格（.btn 默认尺寸） */}
          <button type="button" className="btn" onClick={handleNewConversation} disabled={busy}>
            新对话
          </button>
        </div>
      </header>

      <div className="copilot-messages" ref={listRef}>
        {items.length === 0 && (
          <div className="copilot-greeting">我该如何让你的一天井井有条？</div>
        )}
        {items.map((item, i) => {
          switch (item.kind) {
            case 'user':
              return (
                <div key={i} className="msg msg--user">
                  {item.imageIds && item.imageIds.length > 0 && (
                    <span className="msg-images">
                      {item.imageIds.map((id) => (
                        <img key={id} src={api.uploads.url(id)} alt="消息附图" />
                      ))}
                    </span>
                  )}
                  {item.files && item.files.length > 0 && (
                    <span className="msg-files">
                      {item.files.map((f) => (
                        <span key={f.id} className="msg-file">
                          📄 {f.filename}
                        </span>
                      ))}
                    </span>
                  )}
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
            case 'ask':
              return (
                <div key={i} className="msg msg--ask">
                  <div className="ask-question">❓ {item.question}</div>
                  {item.options.length > 0 && (
                    <div className="ask-options">
                      {item.options.map((opt) => (
                        <button
                          key={opt}
                          type="button"
                          className="ask-option"
                          disabled={busy}
                          onClick={() => void submitMessage(opt)}
                        >
                          {opt}
                        </button>
                      ))}
                    </div>
                  )}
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

      {/* 变更确认区：待确认卡片 + 本次对话已应用（聚合+整批撤销），紧贴输入框上方 */}
      <ChangeCards conversationId={conversationId} />

      {attachments.length > 0 && (
        <div className="attach-previews">
          {attachments.map((a) => (
            <span key={a.id} className="attach-thumb">
              {a.content_type.startsWith('image/') ? (
                <img src={api.uploads.url(a.id)} alt={a.filename} />
              ) : (
                <span className="attach-file" title={a.filename}>
                  📄
                </span>
              )}
              <button
                type="button"
                title="移除"
                onClick={() => setAttachments((prev) => prev.filter((x) => x.id !== a.id))}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}

      {/* 参考 Gemini 输入条：圆角容器内 [＋附件(左)] [文本] [圆形发送]，按钮同高 */}
      <form className="copilot-input" onSubmit={handleSend}>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/png,image/jpeg,image/webp,application/pdf"
          multiple
          hidden
          onChange={handleFiles}
        />
        <button
          type="button"
          className="input-icon-btn"
          title="附加图片或 PDF（课表 / 会议通知 / 作业文档）"
          disabled={busy || uploading}
          onClick={() => fileInputRef.current?.click()}
        >
          {uploading ? '…' : '+'}
        </button>
        <textarea
          ref={textareaRef}
          rows={1}
          value={input}
          onChange={handleInputChange}
          onKeyDown={handleKeyDown}
          maxLength={4000}
          aria-label="给 AI 助手发消息"
        />
        <button
          type="submit"
          className="send-btn"
          title="发送"
          disabled={busy || uploading || !input.trim()}
        >
          {/* 粗描边箭头，比文本 ↑ 更饱满 */}
          <svg
            viewBox="0 0 16 16"
            width="15"
            height="15"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M8 13V3.2" />
            <path d="M3.6 7.4 8 3l4.4 4.4" />
          </svg>
        </button>
      </form>
    </section>
  )
}
