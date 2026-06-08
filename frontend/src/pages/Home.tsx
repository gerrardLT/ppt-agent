import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import { Badge } from '../components/ui/Badge'
import { api } from '../services/api'
import { phaseNames, formatDate, getStatusInfo } from '../utils'
import type { ProjectListItem, ParsedDocument } from '../types'

const ACCEPTED_TYPES = '.pdf,.docx,.doc,.txt,.md'
const MAX_FILES = 5
const MAX_SIZE_MB = 20

/** 热门主题建议 */
const topicSuggestions = [
  'AI 在医疗领域的应用',
  '2025 年全球经济趋势',
  '新能源汽车市场分析',
  '企业数字化转型策略',
]

/** 解析结果单项展示 */
function ParsedDocItem({ doc }: { doc: ParsedDocument }) {
  const [open, setOpen] = useState(false)

  if (doc.error) {
    return (
      <div className="flex items-center gap-2 py-2 text-sm text-error">
        <svg className="w-4 h-4 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
        </svg>
        <span className="truncate">{doc.file_name}</span>
        <span className="text-xs text-muted-soft ml-auto shrink-0">{doc.error}</span>
      </div>
    )
  }

  return (
    <div className="py-2 border-t border-hairline/60 first:border-t-0">
      <div className="flex items-center gap-2 cursor-pointer" onClick={() => setOpen(!open)}>
        <span className="text-xs font-mono px-1.5 py-0.5 rounded bg-canvas text-muted shrink-0">
          {(doc.file_type || '').toUpperCase()}
        </span>
        <span className="text-sm text-ink truncate flex-1">{doc.file_name}</span>
        <span className="text-xs text-muted-soft shrink-0">
          {doc.char_count ? `${(doc.char_count / 1000).toFixed(1)}k 字` : ''}
          {doc.page_count ? ` · ${doc.page_count} 页` : ''}
        </span>
        <svg className={`w-3.5 h-3.5 text-muted-soft transition-transform shrink-0 ${open ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </div>
      {open && (
        <div className="mt-2 pl-7">
          {doc.summary && (
            <div className="mb-2">
              <p className="text-xs text-muted font-medium mb-1">摘要</p>
              <p className="text-xs text-body leading-relaxed">{doc.summary}</p>
            </div>
          )}
          {doc.text && (
            <div>
              <p className="text-xs text-muted font-medium mb-1">解析文本预览</p>
              <pre className="text-xs text-body/80 bg-canvas rounded p-2 max-h-40 overflow-auto whitespace-pre-wrap font-body leading-relaxed">{doc.text}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function Home() {
  const [topic, setTopic] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [parsedDocs, setParsedDocs] = useState<ParsedDocument[]>([])
  const [parsing, setParsing] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [loading, setLoading] = useState(false)
  const [recentProjects, setRecentProjects] = useState<ProjectListItem[]>([])
  // 品牌配置状态
  const [showBrand, setShowBrand] = useState(false)
  const [brandName, setBrandName] = useState('')
  const [brandPrimary, setBrandPrimary] = useState('#2563EB')
  const [brandSecondary, setBrandSecondary] = useState('#7C3AED')
  const [brandAccent, setBrandAccent] = useState('')
  const [brandBgPref, setBrandBgPref] = useState('auto')
  const [brandLogo, setBrandLogo] = useState<File | null>(null)
  const brandLogoRef = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()
  const fileInputRef = useRef<HTMLInputElement>(null)
  // 跟踪当前主题是否是自动建议的，用于决定是否覆盖
  const autoSuggestedRef = useRef(false)
  const lastSuggestionRef = useRef('')

  useEffect(() => {
    api.listProjects().then(res => {
      setRecentProjects(res.projects.slice(0, 6))
    }).catch(() => {})
  }, [])

  const triggerParse = async (newFiles: File[]) => {
    if (newFiles.length === 0) {
      setParsedDocs([])
      // 所有文件移除，清除自动建议的主题
      if (autoSuggestedRef.current) {
        setTopic('')
        autoSuggestedRef.current = false
        lastSuggestionRef.current = ''
      }
      return
    }
    setParsing(true)
    try {
      const res = await api.parseDocuments(newFiles)
      setParsedDocs(res.documents)
      // 自动填充主题：当输入框为空或上次也是自动建议时更新
      if (res.suggested_topic) {
        if (!topic.trim() || autoSuggestedRef.current) {
          setTopic(res.suggested_topic)
          autoSuggestedRef.current = true
          lastSuggestionRef.current = res.suggested_topic
        }
      }
    } catch (err) {
      console.error('解析失败:', err)
      setParsedDocs([])
    } finally {
      setParsing(false)
    }
  }

  const addFiles = (newFiles: FileList | File[]) => {
    const arr = Array.from(newFiles).filter(f => {
      const ext = f.name.split('.').pop()?.toLowerCase() || ''
      if (!['pdf', 'docx', 'doc', 'txt', 'md'].includes(ext)) return false
      if (f.size > MAX_SIZE_MB * 1024 * 1024) return false
      return true
    })
    const updated = [...files, ...arr].slice(0, MAX_FILES)
    setFiles(updated)
    triggerParse(updated)
  }

  const removeFile = (idx: number) => {
    const updated = files.filter((_, i) => i !== idx)
    setFiles(updated)
    triggerParse(updated)
  }

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setDragOver(false)
    if (e.dataTransfer.files.length) addFiles(e.dataTransfer.files)
  }

  const handleGenerate = async (inputTopic?: string) => {
    const finalTopic = (inputTopic || topic).trim()
    if (!finalTopic) return
    setLoading(true)
    try {
      // 如果有品牌配置，先创建品牌
      let brandId: string | undefined
      if (showBrand && brandName.trim()) {
        const brand = await api.createBrand({
          name: brandName.trim(),
          primary_color: brandPrimary,
          secondary_color: brandSecondary,
          accent_color: brandAccent || undefined,
          bg_preference: brandBgPref,
          logo: brandLogo || undefined,
        })
        brandId = brand.id
      }

      let res: { project_id: string }
      if (files.length > 0) {
        res = await api.generateWithFiles(finalTopic, files, true, brandId)
      } else {
        res = await api.generate({ topic: finalTopic, auto_advance: true, brand_id: brandId })
      }
      navigate(`/project/${res.project_id}`)
    } catch (err) {
      alert(`创建失败: ${err}`)
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="max-w-[1200px] mx-auto px-6">
      {/* Hero Section */}
      <section className="py-24 text-center">
        <h1 className="font-display text-6xl font-normal text-ink tracking-tight leading-tight">
          用 AI 创造精美演示文稿
        </h1>
        <p className="mt-5 text-lg text-body max-w-xl mx-auto">
          输入主题，智能生成专业 PPT — 从构思到设计，一键完成
        </p>

        <div className="mt-10 max-w-lg mx-auto flex gap-3">
          <input
            type="text"
            value={topic}
            onChange={e => {
              setTopic(e.target.value)
              // 用户手动修改了主题，标记为非自动建议
              if (autoSuggestedRef.current && e.target.value !== lastSuggestionRef.current) {
                autoSuggestedRef.current = false
              }
            }}
            onKeyDown={e => e.key === 'Enter' && handleGenerate()}
            placeholder={files.length > 0 ? "基于上传文档生成 PPT，确认或修改主题..." : "输入演示文稿主题，例如：AI 发展趋势..."}
            className="flex-1 h-12 px-4 bg-canvas text-ink border border-hairline rounded-md text-base font-body placeholder:text-muted-soft focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/15 transition-colors"
          />
          <Button onClick={() => handleGenerate()} loading={loading} className="h-12 px-6">
            开始生成
          </Button>
        </div>

        {/* 文档上传区域 */}
        <div className="mt-4 max-w-lg mx-auto">
          <div
            onDragOver={e => { e.preventDefault(); setDragOver(true) }}
            onDragLeave={() => setDragOver(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
            className={`
              border border-dashed rounded-lg px-4 py-3 cursor-pointer transition-colors
              flex items-center gap-3
              ${dragOver
                ? 'border-primary bg-primary/5'
                : files.length > 0
                  ? 'border-primary/30 bg-surface-soft'
                  : 'border-hairline hover:border-muted-soft hover:bg-surface-soft/50'
              }
            `}
          >
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={ACCEPTED_TYPES}
              onChange={e => { if (e.target.files) addFiles(e.target.files); e.target.value = '' }}
              className="hidden"
            />
            {/* 图标 */}
            <div className="shrink-0 w-8 h-8 rounded-full bg-surface-soft flex items-center justify-center">
              <svg className="w-4 h-4 text-muted" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M18.375 12.739l-7.693 7.693a4.5 4.5 0 01-6.364-6.364l10.94-10.94A3 3 0 1119.5 7.372L8.552 18.32m.009-.01l-.01.01m5.699-9.941l-7.81 7.81a1.5 1.5 0 002.112 2.13" />
              </svg>
            </div>
            <div className="flex-1 min-w-0">
              {files.length === 0 ? (
                <p className="text-sm text-muted">
                  拖放或点击上传文档
                  <span className="text-muted-soft ml-2">PDF / DOCX / TXT / MD，最多 {MAX_FILES} 个</span>
                </p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {files.map((f, i) => (
                    <span
                      key={i}
                      className="inline-flex items-center gap-1 px-2 py-0.5 text-xs bg-canvas border border-hairline rounded-md text-body max-w-[200px]"
                    >
                      <span className="truncate">{f.name}</span>
                      <button
                        type="button"
                        onClick={e => { e.stopPropagation(); removeFile(i) }}
                        className="shrink-0 text-muted-soft hover:text-error transition-colors"
                        aria-label={`移除 ${f.name}`}
                      >
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </span>
                  ))}
                  {files.length < MAX_FILES && (
                    <span className="text-xs text-muted-soft self-center">+ 添加更多</span>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* 品牌配置（可展开） */}
        <div className="mt-4 max-w-lg mx-auto text-left">
          <button
            type="button"
            onClick={() => setShowBrand(!showBrand)}
            className="flex items-center gap-2 text-sm text-muted hover:text-ink transition-colors mx-auto"
          >
            <svg className={`w-4 h-4 transition-transform ${showBrand ? 'rotate-90' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
            </svg>
            <span>品牌定制（可选）</span>
          </button>

          {showBrand && (
            <div className="mt-3 bg-surface-soft/60 border border-hairline rounded-lg p-4 space-y-4">
              {/* 品牌名称 */}
              <div>
                <label className="block text-xs text-muted font-medium mb-1">品牌名称 *</label>
                <input
                  type="text"
                  value={brandName}
                  onChange={e => setBrandName(e.target.value)}
                  placeholder="例如：Apple、腾讯、华为"
                  className="w-full h-9 px-3 bg-canvas text-ink text-sm border border-hairline rounded-md focus:outline-none focus:border-primary"
                />
              </div>

              {/* Logo 上传 */}
              <div>
                <label className="block text-xs text-muted font-medium mb-1">品牌 Logo（可选）</label>
                <div
                  onClick={() => brandLogoRef.current?.click()}
                  className="border border-dashed border-hairline rounded-md px-3 py-2 cursor-pointer hover:border-muted-soft transition-colors flex items-center gap-2"
                >
                  <input
                    ref={brandLogoRef}
                    type="file"
                    accept=".png,.jpg,.jpeg,.svg,.webp"
                    onChange={e => { if (e.target.files?.[0]) setBrandLogo(e.target.files[0]); e.target.value = '' }}
                    className="hidden"
                  />
                  {brandLogo ? (
                    <>
                      <span className="text-sm text-ink truncate flex-1">{brandLogo.name}</span>
                      <button
                        type="button"
                        onClick={e => { e.stopPropagation(); setBrandLogo(null) }}
                        className="text-muted-soft hover:text-error shrink-0"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                          <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                        </svg>
                      </button>
                    </>
                  ) : (
                    <span className="text-sm text-muted-soft">PNG / JPG / SVG / WebP，≤ 5MB</span>
                  )}
                </div>
              </div>

              {/* 品牌色 */}
              <div className="grid grid-cols-3 gap-3">
                <div>
                  <label className="block text-xs text-muted font-medium mb-1">主色 *</label>
                  <div className="flex items-center gap-2">
                    <input type="color" value={brandPrimary} onChange={e => setBrandPrimary(e.target.value)} className="w-8 h-8 rounded cursor-pointer border border-hairline" />
                    <input
                      type="text"
                      value={brandPrimary}
                      onChange={e => setBrandPrimary(e.target.value)}
                      className="flex-1 h-8 px-2 bg-canvas text-ink text-xs font-mono border border-hairline rounded"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-muted font-medium mb-1">次色 *</label>
                  <div className="flex items-center gap-2">
                    <input type="color" value={brandSecondary} onChange={e => setBrandSecondary(e.target.value)} className="w-8 h-8 rounded cursor-pointer border border-hairline" />
                    <input
                      type="text"
                      value={brandSecondary}
                      onChange={e => setBrandSecondary(e.target.value)}
                      className="flex-1 h-8 px-2 bg-canvas text-ink text-xs font-mono border border-hairline rounded"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-xs text-muted font-medium mb-1">强调色</label>
                  <div className="flex items-center gap-2">
                    <input type="color" value={brandAccent || '#F59E0B'} onChange={e => setBrandAccent(e.target.value)} className="w-8 h-8 rounded cursor-pointer border border-hairline" />
                    <input
                      type="text"
                      value={brandAccent}
                      onChange={e => setBrandAccent(e.target.value)}
                      placeholder="#F59E0B"
                      className="flex-1 h-8 px-2 bg-canvas text-ink text-xs font-mono border border-hairline rounded"
                    />
                  </div>
                </div>
              </div>

              {/* 背景偏好 */}
              <div>
                <label className="block text-xs text-muted font-medium mb-1">背景风格</label>
                <select
                  value={brandBgPref}
                  onChange={e => setBrandBgPref(e.target.value)}
                  className="h-8 px-2 bg-canvas text-ink text-sm border border-hairline rounded"
                >
                  <option value="auto">自动（根据主色亮度）</option>
                  <option value="light">浅色背景</option>
                  <option value="dark">深色背景</option>
                </select>
              </div>

              {/* 色彩预览 */}
              <div className="flex gap-2 items-center">
                <span className="text-xs text-muted-soft">预览：</span>
                <div className="flex gap-1">
                  {[brandPrimary, brandSecondary, brandAccent].filter(Boolean).map((c, i) => (
                    <div key={i} className="w-6 h-6 rounded border border-hairline" style={{ backgroundColor: c }} />
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* 文档解析结果 */}
        {(parsing || parsedDocs.length > 0) && (
          <div className="mt-4 max-w-lg mx-auto text-left">
            <div className="bg-surface-soft/60 border border-hairline rounded-lg p-4">
              <div className="flex items-center gap-2 mb-3">
                {parsing ? (
                  <>
                    <svg className="w-4 h-4 text-primary animate-spin" fill="none" viewBox="0 0 24 24">
                      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                      <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                    </svg>
                    <span className="text-sm text-muted">解析文档中...</span>
                  </>
                ) : (
                  <>
                    <svg className="w-4 h-4 text-success" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                    </svg>
                    <span className="text-sm text-ink font-medium">解析完成，{parsedDocs.length} 个文档</span>
                  </>
                )}
              </div>

              {parsedDocs.map((doc, i) => (
                <ParsedDocItem key={i} doc={doc} />
              ))}
            </div>
          </div>
        )}
      </section>

      {/* Recent Projects */}
      {recentProjects.length > 0 ? (
        <section className="pb-24">
          <h2 className="font-display text-2xl text-ink mb-6">最近的项目</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {recentProjects.map(p => {
              const statusInfo = getStatusInfo(p.status)
              return (
                <Card
                  key={p.id}
                  variant="outline"
                  className="cursor-pointer hover:border-primary/30 transition-colors p-5 overflow-hidden"
                  onClick={() => navigate(p.status === 'completed' ? `/project/${p.id}/result` : `/project/${p.id}`)}
                >
                  {/* 缩略图预览 */}
                  {p.thumbnail_url && (
                    <div className="-mx-5 -mt-5 mb-3 aspect-video overflow-hidden rounded-t-lg bg-surface-soft">
                      <img
                        src={p.thumbnail_url}
                        alt={p.topic}
                        className="w-full h-full object-cover"
                        loading="lazy"
                      />
                    </div>
                  )}
                  <div className="flex items-start justify-between">
                    <h3 className="text-base font-medium text-ink truncate flex-1">{p.topic}</h3>
                    <Badge variant={statusInfo.variant}>{statusInfo.label}</Badge>
                  </div>
                  <p className="mt-2 text-sm text-muted">
                    {phaseNames[p.current_phase] || p.current_phase}
                  </p>
                  <p className="mt-1 text-xs text-muted-soft">
                    {formatDate(p.created_at)}
                  </p>
                </Card>
              )
            })}
          </div>
        </section>
      ) : (
        /* 空状态引导 */
        <section className="pb-24">
          <div className="text-center py-8">
            <div className="w-16 h-16 mx-auto mb-4 rounded-full bg-surface-soft flex items-center justify-center">
              <svg className="w-8 h-8 text-muted" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M19.5 14.25v-2.625a3.375 3.375 0 00-3.375-3.375h-1.5A1.125 1.125 0 0113.5 7.125v-1.5a3.375 3.375 0 00-3.375-3.375H8.25m0 12.75h7.5m-7.5 3H12M10.5 2.25H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 00-9-9z" />
              </svg>
            </div>
            <h3 className="font-display text-xl text-ink mb-2">还没有项目</h3>
            <p className="text-muted text-sm mb-6">在上方输入主题，或使用以下热门主题快速开始</p>
            <div className="flex flex-wrap justify-center gap-2 max-w-md mx-auto">
              {topicSuggestions.map(s => (
                <button
                  key={s}
                  onClick={() => handleGenerate(s)}
                  disabled={loading}
                  className="px-4 py-2 text-sm bg-surface-soft text-body rounded-full hover:bg-surface-card hover:text-ink transition-colors disabled:opacity-50"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        </section>
      )}
    </main>
  )
}
