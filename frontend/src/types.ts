export interface TelemetryReading {
  id: number
  device_id: string
  distance: number
  unit: string
  recorded_at: string
}

export interface DeviceSummary {
  device_id: string
  last_seen: string | null
  latest_reading: TelemetryReading | null
  registration_status?: string | null
  wifi_status?: string | null
  current_ssid?: string | null
  signal_strength_dbm?: number | null
}

export interface DeviceStatus {
  device_id: string
  status: 'online' | 'offline'
  last_seen: string | null
  threshold_seconds: number
}

export interface DeviceListResponse {
  items: DeviceSummary[]
  total: number
}

export interface TelemetryPageResponse {
  items: TelemetryReading[]
  total: number
  limit: number
  offset: number
}

export interface DeviceWithStatus extends DeviceSummary {
  status: DeviceStatus['status'] | 'unknown'
  threshold_seconds: number | null
}

export interface DeviceListResult extends DeviceListResponse {
  items: DeviceWithStatus[]
  statusErrors: string[]
}

export interface AuthSession {
  access_token: string
  token_type: 'bearer'
  expires_in: number
  role: 'Admin' | 'Operator' | 'Viewer'
}

export interface CommandRecord {
  command_id: string
  device_id: string
  action: string
  payload: Record<string, unknown>
  status:
    | 'CREATED'
    | 'PUBLISHED'
    | 'RECEIVED'
    | 'EXECUTING'
    | 'SUCCESS'
    | 'FAILED'
    | 'TIMEOUT'
    | 'CANCELLED'
  failure_reason: string | null
  result: Record<string, unknown> | null
}

export interface DeviceProvisionResponse {
  device_id: string
  provisioning_token: string
  expires_at: string
}
