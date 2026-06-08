import { useState } from 'react'
import { Button } from './ui/Button'
import type { InquiryQuestion } from '../types'

interface InquiryPanelProps {
  questions: InquiryQuestion[]
  onSubmit: (answers: Record<string, string>) => Promise<void>
}

export function InquiryPanel({ questions, onSubmit }: InquiryPanelProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [customInputs, setCustomInputs] = useState<Record<string, string>>({})
  const [showCustom, setShowCustom] = useState<Record<string, boolean>>({})
  const [loading, setLoading] = useState(false)

  // 规范化选项：支持字符串和对象两种格式
  const normalizeOption = (option: string | { value: string; label: string; description?: string }) => {
    if (typeof option === 'string') {
      return { value: option, label: option, description: undefined }
    }
    return { value: option.value, label: option.label, description: option.description }
  }

  const handleSelect = (qid: string, value: string) => {
    setAnswers(prev => ({ ...prev, [qid]: value }))
    setShowCustom(prev => ({ ...prev, [qid]: false }))
  }

  const handleCustomToggle = (qid: string) => {
    setShowCustom(prev => ({ ...prev, [qid]: !prev[qid] }))
    setAnswers(prev => {
      const next = { ...prev }
      delete next[qid]
      return next
    })
  }

  const handleCustomInput = (qid: string, value: string) => {
    setCustomInputs(prev => ({ ...prev, [qid]: value }))
    setAnswers(prev => ({ ...prev, [qid]: value }))
  }

  const allAnswered = questions.every(q => answers[q.id]?.trim())

  const handleSubmit = async () => {
    if (!allAnswered) return
    setLoading(true)
    try {
      await onSubmit(answers)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="bg-canvas border border-primary/20 rounded-lg p-5 mb-6 shadow-sm">
      <h3 className="font-display text-lg text-ink mb-4">
        需要了解更多细节
      </h3>
      <p className="text-sm text-muted mb-5">
        回答以下问题，帮助我们为您制作更好的PPT
      </p>

      <div className="space-y-5">
        {questions.map((q, idx) => (
          <div key={q.id} className="space-y-2">
            <label className="block text-sm font-medium text-ink">
              {idx + 1}. {q.question}
            </label>

            {/* 选项按钮 */}
            <div className="flex flex-wrap gap-2">
              {q.options.map((opt, optIdx) => {
                const { value, label, description } = normalizeOption(opt)
                const isSelected = answers[q.id] === value && !showCustom[q.id]
                return (
                  <button
                    key={value || optIdx}
                    type="button"
                    onClick={() => handleSelect(q.id, value)}
                    title={description}
                    className={`
                      px-3 py-1.5 rounded-md text-sm font-body transition-all
                      ${isSelected
                        ? 'bg-primary text-white shadow-sm'
                        : 'bg-canvas text-ink border border-hairline hover:border-primary/40 hover:bg-primary/5'
                      }
                    `}
                  >
                    {label}
                  </button>
                )
              })}

              {/* 自定义输入切换 */}
              <button
                type="button"
                onClick={() => handleCustomToggle(q.id)}
                className={`
                  px-3 py-1.5 rounded-md text-sm font-body transition-all
                  ${showCustom[q.id]
                    ? 'bg-primary text-white shadow-sm'
                    : 'bg-canvas text-muted border border-hairline hover:border-primary/40'
                  }
                `}
              >
                自定义...
              </button>
            </div>

            {/* 自定义输入框 */}
            {showCustom[q.id] && (
              <input
                type="text"
                value={customInputs[q.id] || ''}
                onChange={e => handleCustomInput(q.id, e.target.value)}
                placeholder="输入您的回答..."
                className="w-full h-9 px-3 bg-canvas text-ink text-sm font-body border border-hairline rounded-md placeholder:text-muted-soft focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/15"
                autoFocus
              />
            )}
          </div>
        ))}
      </div>

      <div className="mt-6">
        <Button
          onClick={handleSubmit}
          loading={loading}
          disabled={!allAnswered}
        >
          提交回答并继续
        </Button>
      </div>
    </div>
  )
}
