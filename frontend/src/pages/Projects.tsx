import { useState, useEffect, useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { Card } from '../components/ui/Card'
import { Badge } from '../components/ui/Badge'
import { Button } from '../components/ui/Button'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { api } from '../services/api'
import { phaseNames, formatDate, getStatusInfo } from '../utils'
import type { ProjectListItem } from '../types'

/** 确认对话框状态 */
type ConfirmState =
  | { type: 'none' }
  | { type: 'delete_one'; id: string; topic: string }
  | { type: 'batch_delete'; count: number }
  | { type: 'delete_all'; count: number }

export function Projects() {
  const [projects, setProjects] = useState<ProjectListItem[]>([])
  const [loading, setLoading] = useState(true)
  const navigate = useNavigate()

  // 选择模式
  const [selectMode, setSelectMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())

  // 操作状态
  const [deletingId, setDeletingId] = useState<string | null>(null)
  const [batchDeleting, setBatchDeleting] = useState(false)
  const [deleteAllLoading, setDeleteAllLoading] = useState(false)
  const [toast, setToast] = useState<{ text: string; type: 'success' | 'error' } | null>(null)
  const [confirmState, setConfirmState] = useState<ConfirmState>({ type: 'none' })

  const showToast = (text: string, type: 'success' | 'error' = 'success') => {
    setToast({ text, type })
    setTimeout(() => setToast(null), 2500)
  }

  const refreshList = useCallback(() => {
    api.listProjects()
      .then(res => setProjects(res.projects))
      .catch(() => {})
      .finally(() => setLoading(false))
  }, [])

  useEffect(() => { refreshList() }, [refreshList])

  // 退出选择模式时清空选中
  const exitSelectMode = () => {
    setSelectMode(false)
    setSelectedIds(new Set())
  }

  // 切换单个项目选中
  const toggleSelect = (id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  // 全选 / 取消全选
  const toggleSelectAll = () => {
    if (selectedIds.size === projects.length) {
      setSelectedIds(new Set())
    } else {
      setSelectedIds(new Set(projects.map(p => p.id)))
    }
  }

  // 单独删除
  const handleDeleteOne = async (e: React.MouseEvent, id: string, topic: string) => {
    e.stopPropagation()
    setConfirmState({ type: 'delete_one', id, topic })
  }

  const executeDeleteOne = async () => {
    if (confirmState.type !== 'delete_one') return
    const { id, topic } = confirmState
    setConfirmState({ type: 'none' })
    setDeletingId(id)
    try {
      await api.deleteProject(id)
      showToast(`已删除「${topic}」`)
      setSelectedIds(prev => { const n = new Set(prev); n.delete(id); return n })
      refreshList()
    } catch (err: any) {
      showToast(err.message || '删除失败', 'error')
    } finally {
      setDeletingId(null)
    }
  }

  // 批量删除选中
  const handleBatchDelete = async () => {
    if (selectedIds.size === 0) return
    setConfirmState({ type: 'batch_delete', count: selectedIds.size })
  }

  const executeBatchDelete = async () => {
    setConfirmState({ type: 'none' })
    setBatchDeleting(true)
    try {
      const res = await api.batchDeleteProjects(Array.from(selectedIds))
      showToast(`已删除 ${res.deleted_count} 个项目`)
      setSelectedIds(new Set())
      setSelectMode(false)
      refreshList()
    } catch (err: any) {
      showToast(err.message || '批量删除失败', 'error')
    } finally {
      setBatchDeleting(false)
    }
  }

  // 一键清空
  const handleDeleteAll = async () => {
    if (projects.length === 0) return
    setConfirmState({ type: 'delete_all', count: projects.length })
  }

  const executeDeleteAll = async () => {
    setConfirmState({ type: 'none' })
    setDeleteAllLoading(true)
    try {
      const res = await api.deleteAllProjects()
      showToast(`已清空全部 ${res.deleted_count} 个项目`)
      setSelectedIds(new Set())
      setSelectMode(false)
      refreshList()
    } catch (err: any) {
      showToast(err.message || '清空失败', 'error')
    } finally {
      setDeleteAllLoading(false)
    }
  }

  // 确认对话框执行分发
  const handleConfirmExecute = () => {
    switch (confirmState.type) {
      case 'delete_one': executeDeleteOne(); break
      case 'batch_delete': executeBatchDelete(); break
      case 'delete_all': executeDeleteAll(); break
    }
  }

  const getConfirmProps = () => {
    switch (confirmState.type) {
      case 'delete_one':
        return { title: '删除项目', message: `确定删除「${confirmState.topic}」？此操作不可撤销。`, confirmLabel: '删除' }
      case 'batch_delete':
        return { title: '批量删除', message: `确定删除选中的 ${confirmState.count} 个项目？此操作不可撤销。`, confirmLabel: `删除 ${confirmState.count} 个` }
      case 'delete_all':
        return { title: '清空所有项目', message: `确定删除全部 ${confirmState.count} 个项目？此操作不可撤销！`, confirmLabel: '全部清空' }
      default:
        return { title: '', message: '', confirmLabel: '' }
    }
  }

  if (loading) {
    return (
      <main className="max-w-[1200px] mx-auto px-6 py-12">
        <div className="space-y-4 animate-pulse">
          <div className="h-10 bg-surface-soft rounded-md w-48" />
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {[1, 2, 3].map(i => (
              <div key={i} className="h-32 bg-surface-soft rounded-lg" />
            ))}
          </div>
        </div>
      </main>
    )
  }

  return (
    <main className="max-w-[1200px] mx-auto px-6 py-12">
      {/* Confirm Dialog */}
      <ConfirmDialog
        open={confirmState.type !== 'none'}
        {...getConfirmProps()}
        loading={deletingId !== null || batchDeleting || deleteAllLoading}
        onConfirm={handleConfirmExecute}
        onCancel={() => setConfirmState({ type: 'none' })}
      />

      {/* Toast */}
      {toast && (
        <div className={`fixed top-6 right-6 z-50 px-5 py-3 rounded-lg shadow-lg text-sm font-medium transition-all ${
          toast.type === 'success' ? 'bg-green-600 text-white' : 'bg-red-600 text-white'
        }`}>
          {toast.text}
        </div>
      )}

      {/* 标题 + 工具栏 */}
      <div className="flex items-center justify-between mb-6 flex-wrap gap-3">
        <h1 className="font-display text-4xl text-ink">所有项目</h1>

        {projects.length > 0 && (
          <div className="flex items-center gap-2">
            {selectMode ? (
              <>
                <Button variant="secondary" onClick={toggleSelectAll}>
                  {selectedIds.size === projects.length ? '取消全选' : '全选'}
                </Button>
                <Button
                  variant="danger"
                  onClick={handleBatchDelete}
                  disabled={selectedIds.size === 0}
                  loading={batchDeleting}
                >
                  删除选中 ({selectedIds.size})
                </Button>
                <Button variant="text" onClick={exitSelectMode}>取消</Button>
              </>
            ) : (
              <>
                <Button variant="secondary" onClick={() => setSelectMode(true)}>
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" />
                  </svg>
                  选择
                </Button>
                <Button variant="danger" onClick={handleDeleteAll} loading={deleteAllLoading}>
                  <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                  </svg>
                  一键清空
                </Button>
              </>
            )}
          </div>
        )}
      </div>

      {/* 项目列表 */}
      {projects.length === 0 ? (
        <Card variant="outline" className="text-center py-16">
          <p className="text-muted text-lg">还没有项目</p>
          <p className="mt-2 text-sm text-muted-soft">在首页输入主题开始创建</p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {projects.map(p => {
            const isSelected = selectedIds.has(p.id)
            const isDeleting = deletingId === p.id
            const statusInfo = getStatusInfo(p.status)

            return (
              <Card
                key={p.id}
                variant="outline"
                className={`relative cursor-pointer transition-all p-5 overflow-hidden ${
                  selectMode
                    ? isSelected
                      ? 'border-primary ring-2 ring-primary/20'
                      : 'border-hairline hover:border-primary/30'
                    : 'hover:border-primary/30'
                }`}
                onClick={() => {
                  if (selectMode) toggleSelect(p.id)
                  else navigate(p.status === 'completed' ? `/project/${p.id}/result` : `/project/${p.id}`)
                }}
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
                {/* 选择模式: 复选框 */}
                {selectMode && (
                  <div className={`absolute top-3 left-3 w-5 h-5 rounded border-2 flex items-center justify-center transition-colors ${
                    isSelected ? 'bg-primary border-primary' : 'border-gray-400'
                  }`}>
                    {isSelected && (
                      <svg className="w-3 h-3 text-white" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M5 13l4 4L19 7" />
                      </svg>
                    )}
                  </div>
                )}

                {/* 卡片内容 */}
                <div className={`${selectMode ? 'pl-6' : ''}`}>
                  <div className="flex items-start justify-between gap-2">
                    <h3 className="text-base font-medium text-ink truncate flex-1">{p.topic}</h3>
                    <Badge variant={statusInfo.variant}>{statusInfo.label}</Badge>
                  </div>
                  <p className="mt-2 text-sm text-muted">{phaseNames[p.current_phase] || p.current_phase}</p>
                  <p className="mt-1 text-xs text-muted-soft">{formatDate(p.created_at)}</p>
                </div>

                {/* 单独删除按钮（非选择模式下显示） */}
                {!selectMode && (
                  <button
                    className={`absolute top-3 right-3 p-1.5 rounded-md transition-all ${
                      isDeleting ? 'text-red-500' : 'text-muted-soft/50 hover:text-red-500 hover:bg-red-50'
                    }`}
                    onClick={(e) => handleDeleteOne(e, p.id, p.topic)}
                    disabled={isDeleting}
                    title="删除项目"
                  >
                    {isDeleting ? (
                      <svg className="animate-spin w-4 h-4" fill="none" viewBox="0 0 24 24">
                        <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                        <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                      </svg>
                    ) : (
                      <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                      </svg>
                    )}
                  </button>
                )}
              </Card>
            )
          })}
        </div>
      )}
    </main>
  )
}
