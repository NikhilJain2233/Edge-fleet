import type {
  AuthSession,
  CommandRecord,
  DeviceProvisionResponse,
  DeviceListResponse,
  DeviceListResult,
  DeviceStatus,
  DeviceWithStatus,
  TelemetryPageResponse,
} from './types'

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
let accessToken: string | null = null

export function setAccessToken(token: string | null): void {
  accessToken = token
}

async function requestJson<T>(
  path: string,
  signal?: AbortSignal,
  init?: RequestInit,
): Promise<T> {
  let response: Response

  try {
    const headers = new Headers(init?.headers)
    headers.set('Accept', 'application/json')
    if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers,
      signal,
    })
  } catch (error) {
    if (signal?.aborted) {
      throw error
    }
    throw new Error(
      `Could not reach the EdgeFleet API. Check the API URL and backend availability.`,
    )
  }

  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    if (response.ok) {
      throw new Error('The EdgeFleet API returned an invalid JSON response.')
    }
  }

  if (!response.ok) {
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body
        ? body.detail
        : null
    const message =
      typeof detail === 'string'
        ? detail
        : typeof detail === 'object' &&
            detail !== null &&
            'message' in detail &&
            typeof detail.message === 'string'
          ? detail.message
          : `API request failed with status ${response.status}.`
    throw new Error(message)
  }

  if (body === null) {
    throw new Error('The EdgeFleet API returned an empty response.')
  }
  return body as T
}

export async function login(
  username: string,
  password: string,
): Promise<AuthSession> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth/token`, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ username, password }),
    })
  } catch {
    throw new Error('Could not reach the EdgeFleet API.')
  }

  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body
        ? body.detail
        : null
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Sign-in failed with status ${response.status}.`,
    )
  }
  if (!isAuthSession(body)) {
    throw new Error('The EdgeFleet API returned an invalid sign-in response.')
  }
  return body
}

export async function fetchSetupStatus(): Promise<boolean> {
  const response = await fetch(`${API_BASE_URL}/api/auth/setup-status`, {
    headers: { Accept: 'application/json' },
  })
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error('Could not determine account setup status.')
  }
  if (
    typeof body !== 'object' ||
    body === null ||
    !('needs_setup' in body) ||
    typeof body.needs_setup !== 'boolean'
  ) {
    throw new Error('The EdgeFleet API returned an invalid setup status.')
  }
  return body.needs_setup
}

export async function setupAccount(
  username: string,
  password: string,
): Promise<void> {
  let response: Response
  try {
    response = await fetch(`${API_BASE_URL}/api/auth/setup`, {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ username, password }),
    })
  } catch {
    throw new Error('Could not reach the EdgeFleet API.')
  }

  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail =
      typeof body === 'object' && body !== null && 'detail' in body
        ? body.detail
        : null
    throw new Error(
      typeof detail === 'string'
        ? detail
        : `Account setup failed with status ${response.status}.`,
    )
  }
}

function isAuthSession(value: unknown): value is AuthSession {
  if (typeof value !== 'object' || value === null) return false
  if (!('access_token' in value) || typeof value.access_token !== 'string') {
    return false
  }
  if (!('expires_in' in value) || typeof value.expires_in !== 'number') {
    return false
  }
  return (
    'token_type' in value &&
    value.token_type === 'bearer' &&
    'role' in value &&
    ['Admin', 'Operator', 'Viewer'].includes(String(value.role))
  )
}

export async function fetchDevices(
  signal: AbortSignal,
): Promise<DeviceListResult> {
  const result = await requestJson<DeviceListResponse>('/api/devices', signal)
  const statusErrors: string[] = []

  const items = await Promise.all(
    result.items.map(async (device): Promise<DeviceWithStatus> => {
      try {
        const status = await requestJson<DeviceStatus>(
          `/api/devices/${encodeURIComponent(device.device_id)}/status`,
          signal,
        )
        return {
          ...device,
          status: status.status,
          threshold_seconds: status.threshold_seconds,
        }
      } catch (error) {
        if (signal.aborted) {
          throw error
        }
        statusErrors.push(device.device_id)
        return {
          ...device,
          status: 'unknown',
          threshold_seconds: null,
        }
      }
    }),
  )

  return { ...result, items, statusErrors }
}

export function fetchDeviceTelemetry(
  deviceId: string,
  limit: number,
  offset: number,
  signal: AbortSignal,
): Promise<TelemetryPageResponse> {
  const query = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  })
  return requestJson(
    `/api/devices/${encodeURIComponent(deviceId)}/telemetry?${query}`,
    signal,
  )
}

export function sendDeviceCommand(
  deviceId: string,
  action: string,
  payload: Record<string, unknown>,
): Promise<CommandRecord> {
  return requestJson(`/api/devices/${encodeURIComponent(deviceId)}/commands`, undefined, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, payload }),
  })
}

export function fetchCommand(commandId: string): Promise<CommandRecord> {
  return requestJson(`/api/commands/${encodeURIComponent(commandId)}`)
}

export function registerDevice(
  deviceId: string,
  name: string,
): Promise<DeviceProvisionResponse> {
  return requestJson('/api/devices', undefined, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ device_id: deviceId, name }),
  })
}
