/**
 * 分类选择器（自定义下拉，替代原生 <select>——原生 option 无法渲染颜色块）。
 * - 选项显示「色点 + 名称」（2026-12-05 用户反馈：不要图标，用颜色）；
 * - 支持内联新建分类：名称 + 预设色板/自定义取色器，创建后自动选中；
 * - 点击外部或 Esc 关闭。
 */
import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import type { Category } from '../../api/types'
import { useCreateCategory } from './hooks'

const PRESET_COLORS = [
  '#6366f1',
  '#3b82f6',
  '#10b981',
  '#f59e0b',
  '#ef4444',
  '#8b5cf6',
  '#ec4899',
  '#64748b',
]

interface Props {
  categories: Category[]
  value: number | ''
  onChange: (id: number | '') => void
  id?: string
}

export function CategoryPicker({ categories, value, onChange, id }: Props) {
  const [open, setOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [newName, setNewName] = useState('')
  const [newColor, setNewColor] = useState(PRESET_COLORS[0])
  const [error, setError] = useState<string | null>(null)
  const rootRef = useRef<HTMLDivElement>(null)
  const createCategory = useCreateCategory()

  const selected = categories.find((c) => c.id === value) ?? null

  // 点击组件外部关闭下拉
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false)
        setCreating(false)
      }
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        setCreating(false)
      }
    }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function handleCreate() {
    const name = newName.trim()
    if (!name) {
      setError('请输入分类名称')
      return
    }
    createCategory.mutate(
      { name, color: newColor },
      {
        onSuccess: (cat) => {
          onChange(cat.id) // 新建后自动选中
          setCreating(false)
          setNewName('')
          setError(null)
          setOpen(false)
        },
        onError: (e) => setError(e instanceof Error ? e.message : '创建失败'),
      },
    )
  }

  return (
    <div className="cat-picker" ref={rootRef}>
      <button
        type="button"
        id={id}
        className="cat-picker-trigger"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
      >
        {selected ? (
          <>
            <span className="dot" style={{ '--chip-color': selected.color } as CSSProperties} />
            {selected.name}
          </>
        ) : (
          <>
            <span className="dot dot--none" />
            <span className="cat-picker-none">无分类</span>
          </>
        )}
        <span className="cat-picker-arrow">▾</span>
      </button>

      {open && (
        <div className="cat-picker-menu" role="listbox">
          <button
            type="button"
            role="option"
            aria-selected={value === ''}
            className={value === '' ? 'cat-option active' : 'cat-option'}
            onClick={() => {
              onChange('')
              setOpen(false)
            }}
          >
            <span className="dot dot--none" />
            无分类
          </button>

          {categories.map((c) => (
            <button
              key={c.id}
              type="button"
              role="option"
              aria-selected={value === c.id}
              className={value === c.id ? 'cat-option active' : 'cat-option'}
              onClick={() => {
                onChange(c.id)
                setOpen(false)
              }}
            >
              <span className="dot" style={{ '--chip-color': c.color } as CSSProperties} />
              {c.name}
            </button>
          ))}

          <div className="cat-picker-sep" />

          {!creating ? (
            <button type="button" className="cat-option cat-option--new" onClick={() => setCreating(true)}>
              ＋ 新建分类
            </button>
          ) : (
            <div className="cat-create">
              <input
                className="cat-create-name"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="分类名称，如「课程」"
                maxLength={50}
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleCreate()
                }}
              />
              <div className="cat-swatches">
                {PRESET_COLORS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    className={newColor === c ? 'swatch active' : 'swatch'}
                    style={{ background: c }}
                    title={c}
                    onClick={() => setNewColor(c)}
                  />
                ))}
                <label className="swatch-custom" title="自定义颜色">
                  <input type="color" value={newColor} onChange={(e) => setNewColor(e.target.value)} />
                </label>
              </div>
              {error && <div className="cat-create-error">{error}</div>}
              <div className="cat-create-actions">
                <button
                  type="button"
                  className="btn"
                  onClick={() => {
                    setCreating(false)
                    setError(null)
                  }}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="btn btn--primary"
                  onClick={handleCreate}
                  disabled={createCategory.isPending}
                >
                  {createCategory.isPending ? '创建中…' : '创建'}
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
