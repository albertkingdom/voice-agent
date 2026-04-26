export type SessionState = 'idle' | 'listening' | 'thinking' | 'speaking'

export interface ModelInfo {
  id: string
  label: string
  type: 'cloud' | 'local' | 'auto'
  requires_key: boolean
  available: boolean
}

export interface WsMessage {
  type: string
  data?: string
  message?: string
  model?: string
  session_id?: string
  reason?: string
  ms?: number
  // Note: api_key is intentionally absent — keys are managed server-side via .env
}
