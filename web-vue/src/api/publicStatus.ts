export type PublicStatusWindow = '15m' | '1h' | '24h'
export type PublicStatusState = 'operational' | 'degraded' | 'outage' | 'no_data'

export interface PublicStatusCounts {
  calls: number
  success: number
  failed: number
  limited: number
  text_review: number
  health_pct: number | null
  state: PublicStatusState
  status_label: string
}

export interface PublicStatusIncident {
  time: string
  model: string
  outcome: string
  outcome_label: string
  status_code: number
  error_code: string
  error_label: string
  duration_ms: number
}

export interface PublicStatusHour extends PublicStatusCounts {
  hour: string
  label: string
}

export interface PublicStatusModel extends PublicStatusCounts {
  model: string
  window: PublicStatusWindow
  recent_errors: PublicStatusIncident[]
  last_error_at: string
  history: PublicStatusHour[]
}

export interface PublicStatusRecentCall {
  time: string
  model: string
  kind_label: string
  outcome: string
  outcome_label: string
  status_code: number
  error_code: string
  error_label: string
  duration_ms: number
}

export interface PublicStatusResponse {
  schema_version: 1
  generated_at: string
  generated_at_label: string
  window: PublicStatusWindow
  window_label: string
  timezone: string
  overall: PublicStatusCounts
  models: PublicStatusModel[]
  recent_calls: PublicStatusRecentCall[]
}

export async function fetchPublicStatus(
  window: PublicStatusWindow,
  signal?: AbortSignal,
): Promise<PublicStatusResponse> {
  const response = await fetch(`/api/public/status?window=${encodeURIComponent(window)}`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
    credentials: 'omit',
    cache: 'no-store',
    signal,
  })
  if (!response.ok) {
    let message = `状态请求失败（HTTP ${response.status}）`
    try {
      const body = await response.json() as { error?: string; detail?: { error?: string } | string }
      const detail = typeof body.detail === 'string' ? body.detail : body.detail?.error
      if (body.error) message = body.error
      else if (detail) message = detail
    } catch {
      // keep the status-code message
    }
    throw new Error(message)
  }
  return await response.json() as PublicStatusResponse
}
