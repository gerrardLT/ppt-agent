export type Phase = 'intent' | 'research' | 'architect' | 'planning' | 'design' | 'qa' | 'completed'

export type PhaseStatus = 'pending' | 'in_progress' | 'waiting_user' | 'completed' | 'failed'

export interface UploadedDocInfo {
  file_name: string
  file_type: string
  page_count: number
  char_count: number
  has_tables: boolean
  summary: string
}

export interface ParsedDocument {
  file_name: string
  file_type?: string
  page_count?: number
  char_count?: number
  has_tables?: boolean
  summary?: string
  text?: string
  error?: string
}

export interface Project {
  id: string
  topic: string
  status: string
  current_phase: Phase
  phase_status: PhaseStatus
  phases_output: Record<string, any>
  inquiry_data?: InquiryData | null
  uploaded_docs?: UploadedDocInfo[] | null
  created_at: string | number
  updated_at?: string | number
  error?: string
}

export interface InquiryQuestion {
  id: string
  question: string
  options: (string | { value: string; label: string; description?: string })[]
}

export interface InquiryData {
  questions: InquiryQuestion[]
  search_context: string
}

export interface ProjectListItem {
  id: string
  topic: string
  status: string
  current_phase: Phase
  created_at: string | number
  thumbnail_url?: string | null
}

export interface ProgressEvent {
  level: string
  message: string
  phase: string
  progress: number | null
  timestamp: number
}

export interface GenerateRequest {
  topic: string
  preferences?: Record<string, any>
  auto_advance?: boolean
  brand_id?: string | null
}

export interface BrandConfig {
  id: string
  name: string
  logo_path?: string | null
  primary_color: string
  secondary_color: string
  accent_color?: string | null
  bg_preference: string
  created_at: number
}

export interface ProjectOutput {
  project_id: string
  report: string
  svgs: string[]
  png_urls: string[]
  animated_urls?: string[]
  qa_score: number | null
  qa_passed: boolean
}
