import { useState } from 'react'
import { Card } from './ui/Card'
import { phaseNames } from '../utils'

interface PhaseOutputProps {
  phasesOutput: Record<string, any>
  currentPhase: string
}

/** 智能格式化输出为可读文本 */
function formatOutput(output: any): string {
  if (typeof output === 'string') return output
  if (!output || typeof output !== 'object') return String(output)

  // 提取关键信息而不是完整 JSON
  const parts: string[] = []

  if (output.pages) {
    const pages = Array.isArray(output.pages) ? output.pages : []
    parts.push(`共 ${pages.length} 页`)
    pages.slice(0, 5).forEach((p: any, i: number) => {
      const title = p.title || p.page_title || `第${i + 1}页`
      parts.push(`  • ${title}`)
    })
    if (pages.length > 5) parts.push(`  • ...还有 ${pages.length - 5} 页`)
  }

  if (output.cover_title) parts.push(`封面: ${output.cover_title}`)
  if (output.toc_title) parts.push(`目录: ${output.toc_title}`)
  if (output.narrative_arc) parts.push(`叙事弧线: ${output.narrative_arc}`)
  if (output.layout_hint) parts.push(`布局: ${output.layout_hint}`)
  if (output.recommended_theme) parts.push(`主题: ${output.recommended_theme}`)
  if (output.qa_score != null) parts.push(`质量分: ${output.qa_score}`)
  if (output.total_pages) parts.push(`总页数: ${output.total_pages}`)

  if (parts.length > 0) return parts.join('\n')

  // 回退：显示简化 JSON
  const json = JSON.stringify(output, null, 2)
  return json.length > 500 ? json.slice(0, 500) + '...' : json
}

export function PhaseOutput({ phasesOutput, currentPhase }: PhaseOutputProps) {
  const outputEntries = Object.entries(phasesOutput).filter(([, v]) => v != null)
  const [expanded, setExpanded] = useState<string | null>(null)

  if (outputEntries.length === 0) {
    return null
  }

  return (
    <div className="space-y-4">
      <h3 className="font-display text-xl text-ink">阶段输出</h3>
      <div className="grid gap-3">
        {outputEntries.map(([phase, output]) => {
          const isExpanded = expanded === phase
          const summary = formatOutput(output)

          return (
            <Card key={phase} variant={phase === currentPhase ? 'cream' : 'outline'} className="p-4">
              <div
                className="flex items-center justify-between cursor-pointer"
                onClick={() => setExpanded(isExpanded ? null : phase)}
              >
                <h4 className="text-sm font-medium text-primary">
                  {phaseNames[phase] || phase}
                </h4>
                <svg className={`w-4 h-4 text-muted transition-transform ${isExpanded ? 'rotate-180' : ''}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                </svg>
              </div>
              <div className={`mt-2 text-sm text-body overflow-hidden transition-all ${isExpanded ? 'max-h-96' : 'max-h-24'}`}>
                <pre className="whitespace-pre-wrap text-xs font-mono text-body bg-surface-soft rounded p-3 leading-relaxed">
                  {summary}
                </pre>
              </div>
            </Card>
          )
        })}
      </div>
    </div>
  )
}
