import { useState } from 'react'
import { Button } from './ui/Button'

interface ActionBarProps {
  phaseStatus: string
  onConfirm: () => Promise<void>
  onRevise: (feedback: string) => Promise<void>
  onRollback: () => Promise<void>
}

export function ActionBar({ phaseStatus, onConfirm, onRevise, onRollback }: ActionBarProps) {
  const [showRevise, setShowRevise] = useState(false)
  const [feedback, setFeedback] = useState('')
  const [loading, setLoading] = useState('')

  const handleConfirm = async () => {
    setLoading('confirm')
    try { await onConfirm() } finally { setLoading('') }
  }

  const handleRevise = async () => {
    if (!feedback.trim()) return
    setLoading('revise')
    try {
      await onRevise(feedback.trim())
      setFeedback('')
      setShowRevise(false)
    } finally { setLoading('') }
  }

  const handleRollback = async () => {
    setLoading('rollback')
    try { await onRollback() } finally { setLoading('') }
  }

  if (phaseStatus !== 'waiting_user') {
    return null
  }

  return (
    <div className="border-t border-hairline pt-4 space-y-3">
      <div className="flex items-center gap-3">
        <Button onClick={handleConfirm} loading={loading === 'confirm'}>
          确认并继续
        </Button>
        <Button variant="secondary" onClick={() => setShowRevise(!showRevise)}>
          修改意见
        </Button>
        <Button variant="text" onClick={handleRollback} loading={loading === 'rollback'}>
          回退上一步
        </Button>
      </div>

      {showRevise && (
        <div className="flex gap-2">
          <input
            type="text"
            value={feedback}
            onChange={e => setFeedback(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && handleRevise()}
            placeholder="输入修改意见..."
            className="flex-1 h-10 px-3.5 bg-canvas text-ink border border-hairline rounded-md text-sm font-body placeholder:text-muted-soft focus:outline-none focus:border-primary focus:ring-2 focus:ring-primary/15"
          />
          <Button onClick={handleRevise} loading={loading === 'revise'}>
            提交
          </Button>
        </div>
      )}
    </div>
  )
}
