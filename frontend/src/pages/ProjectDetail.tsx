import { useState, useEffect, useCallback, Component, type ReactNode, type ErrorInfo } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { api } from '../services/api'
import { WebSocketClient } from '../services/websocket'
import { PhaseProgress } from '../components/PhaseProgress'
import { PhaseLog } from '../components/PhaseLog'
import { PhaseOutput } from '../components/PhaseOutput'
import { ActionBar } from '../components/ActionBar'
import { InquiryPanel } from '../components/InquiryPanel'
import { Badge } from '../components/ui/Badge'
import type { Project, ProgressEvent } from '../types'

// Error Boundary 防止子组件崩溃导致整页白屏
class ErrorBoundary extends Component<
  { children: ReactNode; fallback?: ReactNode },
  { hasError: boolean; error: Error | null }
> {
  state = { hasError: false, error: null as Error | null }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[ErrorBoundary]', error, info.componentStack)
  }

  render() {
    if (this.state.hasError) {
      return this.props.fallback || (
        <div className="bg-red-50 border border-red-200 rounded-lg p-4 my-4">
          <p className="text-error text-sm font-medium">组件渲染出错</p>
          <p className="text-muted text-xs mt-1">{this.state.error?.message}</p>
          <button
            onClick={() => this.setState({ hasError: false, error: null })}
            className="mt-2 text-xs text-primary hover:underline"
          >
            重试
          </button>
        </div>
      )
    }
    return this.props.children
  }
}

export function ProjectDetail() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [project, setProject] = useState<Project | null>(null)
  const [events, setEvents] = useState<ProgressEvent[]>([])
  const [error, setError] = useState('')

  const fetchProject = useCallback(async () => {
    if (!id) return
    try {
      const data = await api.getProject(id)
      setProject(data)
      // 状态变为 completed 时自动跳转到结果页
      if (data.status === 'completed') {
        navigate(`/project/${id}/result`, { replace: true })
      }
    } catch (err: any) {
      setError(err.message)
    }
  }, [id, navigate])

  useEffect(() => {
    fetchProject()
    const interval = setInterval(fetchProject, 3000)
    return () => clearInterval(interval)
  }, [fetchProject])

  // WebSocket 实时日志
  useEffect(() => {
    if (!id) return
    const ws = new WebSocketClient(id)
    ws.connect()
    const unsubscribe = ws.onProgress(event => {
      setEvents(prev => [...prev, event])
    })
    return () => {
      unsubscribe()
      ws.disconnect()
    }
  }, [id])

  // 也拉取 HTTP progress
  useEffect(() => {
    if (!id) return
    api.getProgress(id).then(res => {
      if (res.events.length > 0) setEvents(res.events)
    }).catch(() => {})
  }, [id])

  if (error) {
    return (
      <main className="max-w-[1200px] mx-auto px-6 py-12">
        <div className="text-center">
          <div className="w-16 h-16 mx-auto mb-4 rounded-full bg-red-50 flex items-center justify-center">
            <svg className="w-8 h-8 text-error" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
            </svg>
          </div>
          <p className="text-error text-lg mb-2">加载失败</p>
          <p className="text-muted text-sm mb-4">{error}</p>
          <button onClick={() => { setError(''); fetchProject() }} className="text-primary text-sm hover:underline">
            重试
          </button>
        </div>
      </main>
    )
  }

  if (!project) {
    return (
      <main className="max-w-[1200px] mx-auto px-6 py-12">
        <div className="space-y-4 animate-pulse">
          <div className="h-8 bg-surface-soft rounded-md w-1/3" />
          <div className="h-4 bg-surface-soft rounded w-1/4" />
          <div className="h-12 bg-surface-soft rounded-lg w-full" />
          <div className="h-48 bg-surface-dark rounded-lg w-full" />
        </div>
      </main>
    )
  }

  return (
    <main className="max-w-[1200px] mx-auto px-6 py-8">
      {/* Header */}
      <div className="mb-8">
        <div className="flex items-center gap-3 mb-2">
          <h1 className="font-display text-3xl text-ink">{project.topic}</h1>
          {project.status === 'failed' && <Badge variant="error">失败</Badge>}
          {project.status === 'processing' && <Badge variant="coral">处理中</Badge>}
        </div>
        <p className="text-sm text-muted">项目 ID: {project.id}</p>
      </div>

      {/* 失败状态：显示重试按钮 */}
      {project.status === 'failed' && (
        <div className="mb-8 bg-red-50 border border-red-200 rounded-lg p-5">
          <div className="flex items-start gap-3">
            <svg className="w-5 h-5 text-error mt-0.5 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M12 9v3.75m-9.303 3.376a11.959 11.959 0 01-.107-1.06 11.959 11.959 0 013.168-7.195A11.959 11.959 0 0112 2.25c2.86 0 5.49 1.007 7.539 2.672a11.959 11.959 0 013.168 7.195 11.959 11.959 0 01-.107 1.06M12 15.75h.008v.008H12v-.008z" />
            </svg>
            <div>
              <p className="text-error font-medium text-sm">{project.error || '当前阶段执行失败'}</p>
              <div className="flex gap-2 mt-3">
                <button
                  onClick={async () => { await api.rollback(id!); fetchProject() }}
                  className="px-3 py-1.5 text-sm bg-white text-ink border border-hairline rounded-md hover:border-primary/40 transition-colors"
                >
                  回退重试
                </button>
                <button
                  onClick={() => navigate(`/project/${id}/result`)}
                  className="px-3 py-1.5 text-sm text-primary hover:underline"
                >
                  查看已生成内容
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Phase Progress */}
      <div className="mb-8">
        <PhaseProgress
          currentPhase={project.current_phase}
          phaseStatus={project.phase_status}
          phasesOutput={project.phases_output}
        />
      </div>

      {/* Real-time Log */}
      <div className="mb-8">
        <h3 className="font-display text-xl text-ink mb-3">实时日志</h3>
        <PhaseLog events={events} />
      </div>

      {/* Phase Output */}
      <div className="mb-8">
        <PhaseOutput phasesOutput={project.phases_output} currentPhase={project.current_phase} />
      </div>

      {/* Inquiry Panel - 追问问题 */}
      {project.phase_status === 'waiting_user' &&
       project.current_phase === 'intent' &&
       project.inquiry_data?.questions?.length && (
        <ErrorBoundary>
          <InquiryPanel
            questions={project.inquiry_data.questions}
            onSubmit={async (answers) => {
              await api.submitAnswers(id!, answers)
              fetchProject()
            }}
          />
        </ErrorBoundary>
      )}

      {/* Action Bar - 仅在没有追问时显示 */}
      {!(project.current_phase === 'intent' && project.inquiry_data?.questions?.length) && (
        <ActionBar
          phaseStatus={project.phase_status}
          onConfirm={async () => { await api.confirm(id!); fetchProject() }}
          onRevise={async (feedback) => { await api.revise(id!, feedback); fetchProject() }}
          onRollback={async () => { await api.rollback(id!); fetchProject() }}
        />
      )}
    </main>
  )
}
