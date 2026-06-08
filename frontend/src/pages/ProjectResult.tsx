import { useState, useEffect, useCallback } from 'react'
import { useParams, Link } from 'react-router-dom'
import { api } from '../services/api'
import { Button } from '../components/ui/Button'
import { Card } from '../components/ui/Card'
import type { ProjectOutput } from '../types'

/** QA分数等级与颜色 */
function getScoreLevel(score: number | null): { color: string; label: string; icon: string } {
  if (score === null) return { color: 'text-muted', label: '未评分', icon: '○' }
  if (score >= 90) return { color: 'text-success', label: '优秀', icon: '✓' }
  if (score >= 80) return { color: 'text-primary', label: '良好', icon: '✓' }
  if (score >= 70) return { color: 'text-warning', label: '一般', icon: '△' }
  return { color: 'text-error', label: '待改进', icon: '×' }
}

export function ProjectResult() {
  const { id } = useParams<{ id: string }>()
  const [output, setOutput] = useState<ProjectOutput | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [lightboxIdx, setLightboxIdx] = useState<number | null>(null)
  const [downloadFormat, setDownloadFormat] = useState<'image' | 'editable'>('image')
  const [presentationMode, setPresentationMode] = useState(false)

  // ESC关闭 + 左右键切换
  const handleKeyDown = useCallback((e: KeyboardEvent) => {
    if (lightboxIdx === null) return
    if (e.key === 'Escape') setLightboxIdx(null)
    if (e.key === 'ArrowLeft' && output?.png_urls) setLightboxIdx(i => i !== null && i > 0 ? i - 1 : i)
    if (e.key === 'ArrowRight' && output?.png_urls) setLightboxIdx(i => i !== null && i < output.png_urls.length - 1 ? i + 1 : i)
  }, [lightboxIdx, output])

  useEffect(() => {
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [handleKeyDown])

  useEffect(() => {
    if (!id) return
    api.getOutput(id)
      .then(setOutput)
      .catch(err => setError(err.message))
      .finally(() => setLoading(false))
  }, [id])

  if (loading) {
    return (
      <main className="max-w-[1200px] mx-auto px-6 py-12">
        <div className="space-y-6 animate-pulse">
          <div className="h-8 bg-surface-soft rounded-md w-1/3" />
          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            {[1, 2, 3, 4].map(i => (
              <div key={i} className="aspect-video bg-surface-soft rounded-lg" />
            ))}
          </div>
        </div>
      </main>
    )
  }

  if (error) {
    return (
      <main className="max-w-[1200px] mx-auto px-6 py-12">
        <p className="text-error">{error}</p>
        <Link to={`/project/${id}`} className="text-primary text-sm mt-2 inline-block">
          返回项目详情
        </Link>
      </main>
    )
  }

  if (!output) return null

  const hasPng = output.png_urls && output.png_urls.length > 0
  const hasSvg = output.svgs && output.svgs.length > 0

  return (
    <main className="max-w-[1200px] mx-auto px-6 py-8">
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="font-display text-3xl text-ink">生成结果</h1>
          {output.qa_score !== null && (() => {
            const level = getScoreLevel(output.qa_score)
            return (
              <div className="mt-2 flex items-center gap-3">
                <div className={`flex items-center gap-1.5 ${level.color}`}>
                  <span className="text-lg">{level.icon}</span>
                  <span className="text-2xl font-medium">{output.qa_score}</span>
                  <span className="text-sm">/ 100</span>
                </div>
                <span className={`text-sm px-2 py-0.5 rounded-full bg-surface-soft ${level.color}`}>
                  {level.label}
                </span>
                <span className="text-xs text-muted-soft">
                  {output.png_urls.length} 页幻灯片
                </span>
              </div>
            )
          })()}
        </div>
        <div className="flex items-center gap-3">
          {output.animated_urls && output.animated_urls.length > 0 && (
            <Button variant="secondary" onClick={() => setPresentationMode(true)}>
              演示模式
            </Button>
          )}
          <select
            value={downloadFormat}
            onChange={e => setDownloadFormat(e.target.value as 'image' | 'editable')}
            className="px-3 py-2 rounded-lg border border-border bg-surface text-sm text-ink focus:outline-none focus:ring-2 focus:ring-primary"
          >
            <option value="image">图片型 PPTX</option>
            <option value="editable">可编辑 PPTX</option>
          </select>
          <a href={api.getDownloadUrl(id!, downloadFormat)} download>
            <Button>下载 PPTX</Button>
          </a>
        </div>
      </div>

      {/* PNG Slides Preview (新流程) */}
      {hasPng && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {output.png_urls.map((url, idx) => (
            <Card key={idx} variant="dark" className="p-4 group">
              <p className="text-on-dark-soft text-xs mb-2">第 {idx + 1} 页</p>
              <div
                className="w-full aspect-video bg-surface-dark-elevated rounded overflow-hidden flex items-center justify-center cursor-zoom-in"
                onClick={() => setLightboxIdx(idx)}
              >
                <img
                  src={url}
                  alt={`幻灯片 第${idx + 1}页`}
                  className="w-full h-full object-contain transition-transform group-hover:scale-[1.02]"
                  loading="lazy"
                />
              </div>
            </Card>
          ))}
        </div>
      )}

      {/* SVG Slides Preview (旧流程兼容) */}
      {!hasPng && hasSvg && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {output.svgs.map((svg, idx) => (
            <Card key={idx} variant="dark" className="p-4">
              <p className="text-on-dark-soft text-xs mb-2">第 {idx + 1} 页</p>
              <div
                className="w-full aspect-video bg-surface-dark-elevated rounded overflow-hidden flex items-center justify-center"
                dangerouslySetInnerHTML={{ __html: typeof svg === 'string' ? svg : '' }}
              />
            </Card>
          ))}
        </div>
      )}

      {/* 无任何幻灯片 */}
      {!hasPng && !hasSvg && (
        <Card variant="outline" className="text-center py-16">
          <p className="text-muted">暂无幻灯片预览</p>
        </Card>
      )}

      {/* Report */}
      {output.report && (
        <div className="mt-8">
          <h2 className="font-display text-2xl text-ink mb-4">生成报告</h2>
          <Card variant="outline" className="p-6">
            <pre className="whitespace-pre-wrap text-sm text-body font-body">{output.report}</pre>
          </Card>
        </div>
      )}

      {/* Lightbox */}
      {lightboxIdx !== null && hasPng && (
        <div
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/80 backdrop-blur-sm cursor-zoom-out"
          onClick={() => setLightboxIdx(null)}
        >
          {/* 关闭按钮 */}
          <button
            className="absolute top-4 right-4 text-white/70 hover:text-white transition-colors z-10"
            onClick={() => setLightboxIdx(null)}
            aria-label="关闭"
          >
            <svg className="w-8 h-8" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>

          {/* 上一张 */}
          {lightboxIdx > 0 && (
            <button
              className="absolute left-4 top-1/2 -translate-y-1/2 text-white/70 hover:text-white transition-colors z-10 p-2 rounded-full bg-white/10 hover:bg-white/20"
              onClick={(e) => { e.stopPropagation(); setLightboxIdx(lightboxIdx - 1) }}
              aria-label="上一张"
            >
              <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M15 19l-7-7 7-7" />
              </svg>
            </button>
          )}

          {/* 下一张 */}
          {lightboxIdx < output.png_urls.length - 1 && (
            <button
              className="absolute right-4 top-1/2 -translate-y-1/2 text-white/70 hover:text-white transition-colors z-10 p-2 rounded-full bg-white/10 hover:bg-white/20"
              onClick={(e) => { e.stopPropagation(); setLightboxIdx(lightboxIdx + 1) }}
              aria-label="下一张"
            >
              <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                <path strokeLinecap="round" strokeLinejoin="round" d="M9 5l7 7-7 7" />
              </svg>
            </button>
          )}

          {/* 图片 */}
          <div className="max-w-[90vw] max-h-[90vh]" onClick={(e) => e.stopPropagation()}>
            <img
              src={output.png_urls[lightboxIdx]}
              alt={`幻灯片 第${lightboxIdx + 1}页`}
              className="max-w-full max-h-[85vh] object-contain rounded-lg shadow-2xl"
            />
            <p className="text-center text-white/70 text-sm mt-3">
              {lightboxIdx + 1} / {output.png_urls.length}
            </p>
          </div>
        </div>
      )}

      {/* 演示模式 — 全屏 iframe 播放动画幻灯片 */}
      {presentationMode && id && (
        <div className="fixed inset-0 z-[200] bg-[#0B1120]">
          <iframe
            src={api.getAnimatedViewerUrl(id)}
            className="w-full h-full border-none"
            title="演示模式"
            allow="autoplay"
          />
          <button
            className="absolute top-4 left-4 z-10 bg-white/10 hover:bg-white/20 text-white rounded-lg px-4 py-2 text-sm backdrop-blur-sm border border-white/10 transition-colors"
            onClick={() => setPresentationMode(false)}
          >
            退出演示
          </button>
        </div>
      )}
    </main>
  )
}
