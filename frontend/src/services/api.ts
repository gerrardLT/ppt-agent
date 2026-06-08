import type { GenerateRequest, Project, ProjectListItem, ProjectOutput, ProgressEvent, ParsedDocument, BrandConfig } from '../types'

const BASE_URL = '/api'

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const isFormData = options?.body instanceof FormData
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: isFormData ? {} : { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(err.detail || `HTTP ${res.status}`)
  }
  return res.json()
}

export const api = {
  generate(data: GenerateRequest) {
    return request<{ project_id: string; status: string; message: string }>('/generate', {
      method: 'POST',
      body: JSON.stringify(data),
    })
  },

  generateWithFiles(topic: string, files: File[], autoAdvance = true, brandId?: string) {
    const formData = new FormData()
    formData.append('topic', topic)
    formData.append('auto_advance', String(autoAdvance))
    if (brandId) formData.append('brand_id', brandId)
    files.forEach(f => formData.append('files', f))
    return request<{ project_id: string; status: string; message: string; uploaded_docs?: { file_name: string; file_type: string; char_count: number }[] }>('/generate-with-files', {
      method: 'POST',
      body: formData,
    })
  },

  createBrand(data: {
    name: string
    primary_color: string
    secondary_color: string
    accent_color?: string
    bg_preference?: string
    logo?: File
  }) {
    const formData = new FormData()
    formData.append('name', data.name)
    formData.append('primary_color', data.primary_color)
    formData.append('secondary_color', data.secondary_color)
    if (data.accent_color) formData.append('accent_color', data.accent_color)
    formData.append('bg_preference', data.bg_preference || 'auto')
    if (data.logo) formData.append('logo', data.logo)
    return request<BrandConfig>('/brands', {
      method: 'POST',
      body: formData,
    })
  },

  parseDocuments(files: File[]) {
    const formData = new FormData()
    files.forEach(f => formData.append('files', f))
    return request<{ documents: ParsedDocument[]; suggested_topic: string }>('/parse-documents', {
      method: 'POST',
      body: formData,
    })
  },

  getProject(id: string) {
    return request<Project>(`/project/${id}`)
  },

  listProjects() {
    return request<{ projects: ProjectListItem[] }>('/projects')
  },

  confirm(id: string) {
    return request<{ message: string; current_phase?: string }>(`/project/${id}/confirm`, {
      method: 'POST',
    })
  },

  revise(id: string, feedback: string) {
    return request<{ message: string }>(`/project/${id}/revise`, {
      method: 'POST',
      body: JSON.stringify({ feedback }),
    })
  },

  rollback(id: string) {
    return request<{ message: string; current_phase: string }>(`/project/${id}/rollback`, {
      method: 'POST',
    })
  },

  getOutput(id: string) {
    return request<ProjectOutput>(`/project/${id}/output`)
  },

  getProgress(id: string) {
    return request<{ events: ProgressEvent[] }>(`/project/${id}/progress`)
  },

  getDownloadUrl(id: string, format: 'image' | 'editable' = 'image') {
    return `${BASE_URL}/project/${id}/download?format=${format}`
  },

  getAnimatedViewerUrl(id: string) {
    return `${BASE_URL}/project/${id}/animated-viewer`
  },

  getAnimatedSlideUrl(id: string, page: number) {
    const p = String(page).padStart(2, '0')
    return `${BASE_URL}/project/${id}/animated/page_${p}.html`
  },

  submitAnswers(id: string, answers: Record<string, string>) {
    return request<{ message: string }>(`/project/${id}/answer`, {
      method: 'POST',
      body: JSON.stringify({ answers }),
    })
  },

  deleteProject(id: string) {
    return request<{ message: string; id: string }>(`/project/${id}`, {
      method: 'DELETE',
    })
  },

  batchDeleteProjects(ids: string[]) {
    return request<{ message: string; deleted_count: number }>('/projects/batch-delete', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    })
  },

  deleteAllProjects() {
    return request<{ message: string; deleted_count: number }>('/projects', {
      method: 'DELETE',
    })
  },
}
