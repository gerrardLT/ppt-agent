/** 阶段名称映射（单一来源，避免重复定义） */
export const phaseNames: Record<string, string> = {
  intent: '意图理解',
  research: '研究分析',
  architect: '架构设计',
  planning: '内容规划',
  design: '视觉设计',
  qa: '质量检查',
  completed: '已完成',
}

/**
 * 格式化日期显示
 * 后端返回 Unix 秒级时间戳，JS Date 需要毫秒
 */
export function formatDate(dateValue: string | number): string {
  if (typeof dateValue === 'number') {
    // Unix 秒级时间戳 → 毫秒
    return new Date(dateValue * 1000).toLocaleDateString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    })
  }
  // 字符串格式直接解析
  return new Date(dateValue).toLocaleDateString('zh-CN')
}

/** 获取状态徽章的文本和颜色 */
export function getStatusInfo(status: string): { label: string; variant: 'success' | 'coral' | 'error' | 'muted' } {
  switch (status) {
    case 'completed': return { label: '已完成', variant: 'success' }
    case 'processing': return { label: '进行中', variant: 'coral' }
    case 'failed': return { label: '失败', variant: 'error' }
    default: return { label: '等待中', variant: 'muted' }
  }
}
