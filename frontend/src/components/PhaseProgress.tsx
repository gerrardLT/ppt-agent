import type { Phase, PhaseStatus } from '../types'
import { phaseNames } from '../utils'

interface PhaseProgressProps {
  currentPhase: Phase
  phaseStatus: PhaseStatus
  phasesOutput: Record<string, any>
}

const phaseKeys: Phase[] = ['intent', 'research', 'architect', 'planning', 'design', 'qa']
const phases = phaseKeys.map(key => ({ key, label: phaseNames[key] || key }))

export function PhaseProgress({ currentPhase, phaseStatus, phasesOutput }: PhaseProgressProps) {
  const currentIdx = phases.findIndex(p => p.key === currentPhase)

  return (
    <div className="flex items-center gap-1 overflow-x-auto pb-2">
      {phases.map((phase, idx) => {
        const isCompleted = idx < currentIdx || (idx === currentIdx && phaseStatus === 'completed') || !!phasesOutput[phase.key]
        const isCurrent = idx === currentIdx && phaseStatus !== 'completed'
        const isFailed = isCurrent && phaseStatus === 'failed'

        return (
          <div key={phase.key} className="flex items-center">
            {idx > 0 && (
              <div className={`w-6 h-0.5 ${isCompleted ? 'bg-primary' : 'bg-hairline'}`} />
            )}
            <div className="flex flex-col items-center min-w-[72px]">
              <div className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-medium transition-all ${
                isCompleted ? 'bg-primary text-on-primary' :
                isFailed ? 'bg-error text-on-primary' :
                isCurrent ? 'bg-primary/15 text-primary border-2 border-primary' :
                'bg-surface-soft text-muted border border-hairline'
              }`}>
                {isCompleted ? (
                  <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2.5}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                  </svg>
                ) : isCurrent && phaseStatus === 'in_progress' ? (
                  <svg className="w-4 h-4 animate-spin" viewBox="0 0 24 24" fill="none">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                  </svg>
                ) : (
                  idx + 1
                )}
              </div>
              <span className={`mt-1.5 text-xs whitespace-nowrap ${
                isCurrent ? 'text-primary font-medium' :
                isCompleted ? 'text-ink' : 'text-muted'
              }`}>
                {phase.label}
              </span>
            </div>
          </div>
        )
      })}
    </div>
  )
}
