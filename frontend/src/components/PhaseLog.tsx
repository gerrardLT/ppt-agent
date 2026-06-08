import { useState, useEffect, useRef } from 'react'
import type { ProgressEvent } from '../types'

interface PhaseLogProps {
  events: ProgressEvent[]
}

export function PhaseLog({ events }: PhaseLogProps) {
  const bottomRef = useRef<HTMLDivElement>(null)
  const [collapsed, setCollapsed] = useState(false)

  useEffect(() => {
    if (!collapsed) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [events.length])

  if (events.length === 0) {
    return (
      <div className="bg-surface-dark rounded-lg p-6 h-48 flex items-center justify-center">
        <div className="flex items-center gap-2">
          <svg className="w-4 h-4 animate-spin text-on-dark-soft" viewBox="0 0 24 24" fill="none">
            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
          </svg>
          <p className="text-on-dark-soft text-sm">等待日志...</p>
        </div>
      </div>
    )
  }

  return (
    <div>
      {/* 工具栏 */}
      <div className="flex items-center justify-between mb-2">
        <span className="text-xs text-muted">{events.length} 条日志</span>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="text-xs text-muted hover:text-ink transition-colors flex items-center gap-1"
          >
            <svg className={`w-3.5 h-3.5 transition-transform ${collapsed ? '' : 'rotate-180'}`} fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}>
              <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
            </svg>
            {collapsed ? '展开' : '收起'}
          </button>
        </div>
      </div>

      {/* 日志区域 */}
      <div className={`bg-surface-dark rounded-lg overflow-y-auto font-mono text-sm transition-all duration-300 ${
        collapsed ? 'h-0 p-0 overflow-hidden opacity-0' : 'h-80 p-4 opacity-100'
      }`}>
        {events.map((event, i) => (
          <div key={i} className="flex gap-2 py-1 hover:bg-white/5 px-1 rounded">
            <span className="text-on-dark-soft shrink-0 tabular-nums">
              {new Date(event.timestamp * 1000).toLocaleTimeString('zh-CN')}
            </span>
            <span className={`${
              event.level === 'error' ? 'text-error' :
              event.level === 'warning' ? 'text-warning' :
              event.level === 'success' ? 'text-success' :
              'text-on-dark'
            }`}>
              {event.message}
            </span>
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
    </div>
  )
}
