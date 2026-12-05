import { useEffect, useState } from 'react'

/** 后端 /api/health 的响应结构（阶段 1 起会迁移到 src/api/ 统一维护类型） */
interface HealthResponse {
  status: string
  service: string
  version: string
}

type CheckState =
  | { phase: 'loading' }
  | { phase: 'ok'; data: HealthResponse }
  | { phase: 'error'; message: string }

function App() {
  const [check, setCheck] = useState<CheckState>({ phase: 'loading' })

  useEffect(() => {
    fetch('/api/health')
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        return res.json() as Promise<HealthResponse>
      })
      .then((data) => setCheck({ phase: 'ok', data }))
      .catch((err: unknown) =>
        setCheck({ phase: 'error', message: err instanceof Error ? err.message : String(err) }),
      )
  }, [])

  return (
    <main className="container">
      <header>
        <h1>📅 AI 智能日程与学习规划助手</h1>
        <p className="subtitle">阶段 0 · 项目骨架已就绪</p>
      </header>

      <section className="card">
        <h2>后端连通性自检</h2>
        {check.phase === 'loading' && <p>⏳ 正在检查后端服务…</p>}
        {check.phase === 'ok' && (
          <p className="ok">
            ✅ 后端正常：<code>{check.data.service}</code> v{check.data.version} ·{' '}
            经由 Vite 代理 <code>/api → localhost:8000</code>
          </p>
        )}
        {check.phase === 'error' && (
          <p className="error">
            ❌ 无法连接后端（{check.message}）。请在 <code>backend/</code> 目录启动：
            <code>.venv/Scripts/python -m uvicorn app.main:app --reload</code>
          </p>
        )}
      </section>

      <section className="card">
        <h2>接下来</h2>
        <ul className="roadmap">
          <li>阶段 1：数据模型 + 日程/待办/分类 CRUD API</li>
          <li>阶段 2：日历核心视图 + Todo 面板 + 拖拽入日历</li>
          <li>阶段 3：Agent 核心 —— Qwen 工具调用循环 + 流式聊天侧边栏</li>
          <li>阶段 4：人机协同 —— 预览确认 / Diff 高亮 / 撤销</li>
          <li>阶段 5-8：澄清追问、截图导课表、PDF 学习规划、动态重排</li>
        </ul>
        <p className="hint">完整计划见 docs/development-plan.md，架构设计见 docs/architecture.md</p>
      </section>
    </main>
  )
}

export default App
