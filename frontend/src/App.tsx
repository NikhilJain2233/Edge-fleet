import { useEffect, useMemo, useState } from 'react'
import {
  fetchDeviceTelemetry,
  fetchDevices,
  fetchSetupStatus,
  login,
  setAccessToken,
  setupAccount,
} from './api'
import { TelemetryChart } from './components/TelemetryChart'
import type {
  AuthSession,
  DeviceWithStatus,
  TelemetryReading,
} from './types'
import './App.css'

const POLL_INTERVAL_MS = 15_000

function formatDate(value: string | null): string {
  if (!value) return 'Never'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Never'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date)
}

function Dashboard({
  role,
  onLogout,
}: {
  role: AuthSession['role']
  onLogout: () => void
}) {
  const [devices, setDevices] = useState<DeviceWithStatus[]>([])
  const [selectedDeviceId, setSelectedDeviceId] = useState<string | null>(null)
  const [readings, setReadings] = useState<TelemetryReading[]>([])
  const [isLoading, setIsLoading] = useState(true)
  const [isChartLoading, setIsChartLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let active = true
    let controller = new AbortController()

    const refresh = async () => {
      try {
        const result = await fetchDevices(controller.signal)
        if (!active) return
        setDevices(result.items)
        setError(null)
        setLastUpdated(new Date())
        setSelectedDeviceId((current) =>
          current && result.items.some((device) => device.device_id === current)
            ? current
            : (result.items[0]?.device_id ?? null),
        )
      } catch (cause) {
        if (!active) return
        setError(cause instanceof Error ? cause.message : 'Unable to load devices.')
      } finally {
        if (active) setIsLoading(false)
      }
    }

    void refresh()
    const timer = window.setInterval(() => {
      controller.abort()
      controller = new AbortController()
      void refresh()
    }, POLL_INTERVAL_MS)
    return () => {
      active = false
      window.clearInterval(timer)
      controller.abort()
    }
  }, [refreshKey])

  useEffect(() => {
    if (!selectedDeviceId) {
      setReadings([])
      return
    }

    let active = true
    let controller = new AbortController()
    const refreshHistory = async () => {
      setIsChartLoading(true)
      try {
        const result = await fetchDeviceTelemetry(
          selectedDeviceId,
          50,
          0,
          controller.signal,
        )
        if (active) setReadings(result.items)
      } catch {
        if (active) setReadings([])
      } finally {
        if (active) setIsChartLoading(false)
      }
    }

    void refreshHistory()
    const timer = window.setInterval(() => {
      controller.abort()
      controller = new AbortController()
      void refreshHistory()
    }, POLL_INTERVAL_MS)
    return () => {
      active = false
      window.clearInterval(timer)
      controller.abort()
    }
  }, [selectedDeviceId])

  const selectedDevice = devices.find(
    (device) => device.device_id === selectedDeviceId,
  )
  const onlineCount = devices.filter((device) => device.status === 'online').length
  const offlineCount = devices.filter((device) => device.status === 'offline').length
  const unknownCount = devices.length - onlineCount - offlineCount
  const latestReading = selectedDevice?.latest_reading
  const statusTotal = devices.length || 1
  const statusSegments = useMemo(
    () => [
      { label: 'Online', count: onlineCount, className: 'online' },
      { label: 'Offline', count: offlineCount, className: 'offline' },
      { label: 'Unknown', count: unknownCount, className: 'unknown' },
    ],
    [offlineCount, onlineCount, unknownCount],
  )

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="EdgeFleet dashboard">
          <span className="brand-mark">EF</span>
          <span>EdgeFleet</span>
        </a>
        <div className="topbar-actions">
          {lastUpdated && (
            <span className="last-updated">
              Updated {lastUpdated.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}
            </span>
          )}
          <button
            className="button button-secondary"
            type="button"
            onClick={() => setRefreshKey((value) => value + 1)}
          >
            Refresh
          </button>
          <button className="button button-quiet" type="button" onClick={onLogout}>
            Sign out
          </button>
        </div>
      </header>

      <main className="dashboard">
        <div className="page-heading">
          <div>
            <p className="eyebrow">Operations</p>
            <h1>Fleet dashboard</h1>
          </div>
          <span className="role-label">{role}</span>
        </div>

        {error && (
          <div className="alert" role="alert">
            <strong>Unable to load fleet data</strong>
            <span>{error}</span>
          </div>
        )}

        <section className="metrics" aria-label="Fleet summary">
          <article className="metric">
            <span>Total devices</span>
            <strong>{isLoading ? '—' : devices.length}</strong>
            <small>Registered inventory</small>
          </article>
          <article className="metric">
            <span>Online</span>
            <strong>{isLoading ? '—' : onlineCount}</strong>
            <small>Currently available</small>
          </article>
          <article className="metric">
            <span>Offline</span>
            <strong>{isLoading ? '—' : offlineCount}</strong>
            <small>Not currently reporting</small>
          </article>
          <article className="metric">
            <span>Selected reading</span>
            <strong>
              {latestReading
                ? `${latestReading.distance.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${latestReading.unit}`
                : '—'}
            </strong>
            <small>{selectedDeviceId ?? 'No device selected'}</small>
          </article>
        </section>

        <section className="content-grid">
          <section className="panel inventory-panel" aria-labelledby="devices-heading">
            <div className="panel-heading">
              <div>
                <p className="panel-kicker">Inventory</p>
                <h2 id="devices-heading">Devices</h2>
              </div>
              <span>{devices.length} total</span>
            </div>

            {isLoading ? (
              <p className="empty-state">Loading devices…</p>
            ) : devices.length === 0 ? (
              <p className="empty-state">No devices returned by the API.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Device</th>
                      <th>Status</th>
                      <th>Last seen</th>
                    </tr>
                  </thead>
                  <tbody>
                    {devices.map((device) => (
                      <tr
                        key={device.device_id}
                        className={selectedDeviceId === device.device_id ? 'selected' : ''}
                        onClick={() => setSelectedDeviceId(device.device_id)}
                      >
                        <td>
                          <button
                            type="button"
                            className="device-select"
                            onClick={() => setSelectedDeviceId(device.device_id)}
                          >
                            {device.device_id}
                          </button>
                        </td>
                        <td>
                          <span className={`status status-${device.status}`}>
                            {device.status}
                          </span>
                        </td>
                        <td>{formatDate(device.last_seen)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <aside className="panel status-panel" aria-labelledby="status-heading">
            <div className="panel-heading">
              <div>
                <p className="panel-kicker">Overview</p>
                <h2 id="status-heading">Fleet status</h2>
              </div>
            </div>
            <div className="status-bar" aria-label="Fleet status distribution">
              {statusSegments.map((segment) => (
                <span
                  key={segment.label}
                  className={segment.className}
                  style={{ width: `${devices.length ? (segment.count / statusTotal) * 100 : 0}%` }}
                />
              ))}
            </div>
            <div className="status-list">
              {statusSegments.map((segment) => (
                <div key={segment.label}>
                  <span><i className={segment.className} />{segment.label}</span>
                  <strong>{segment.count}</strong>
                </div>
              ))}
            </div>
          </aside>
        </section>

        <section className="panel chart-panel" aria-labelledby="chart-heading">
          <div className="panel-heading">
            <div>
              <p className="panel-kicker">Telemetry</p>
              <h2 id="chart-heading">
                {selectedDeviceId ? `Distance · ${selectedDeviceId}` : 'Distance'}
              </h2>
            </div>
            {isChartLoading && <span>Updating</span>}
          </div>
          {selectedDeviceId ? (
            <TelemetryChart readings={readings} />
          ) : (
            <p className="empty-state">Select a device to view telemetry.</p>
          )}
        </section>
      </main>
    </div>
  )
}

function App() {
  const [session, setSession] = useState<AuthSession | null>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [view, setView] = useState<'login' | 'setup'>('login')

  useEffect(() => {
    let active = true
    void fetchSetupStatus()
      .then((required) => {
        if (!active) return
        setView(required ? 'setup' : 'login')
      })
      .catch((cause: unknown) => {
        if (!active) return
        setError(cause instanceof Error ? cause.message : 'Could not load setup status.')
      })
    return () => {
      active = false
    }
  }, [])

  if (session) {
    return (
      <Dashboard
        role={session.role}
        onLogout={() => {
          setAccessToken(null)
          setSession(null)
        }}
      />
    )
  }

  return (
    <main className="login-shell">
      <form
        className="login-panel"
        onSubmit={(event) => {
          event.preventDefault()
          setError(null)
          if (view === 'setup' && password !== confirmPassword) {
            setError('Passwords do not match.')
            return
          }
          setIsSubmitting(true)
          if (view === 'setup') {
            void setupAccount(username, password)
              .then(async () => {
                const result = await login(username, password)
                setAccessToken(result.access_token)
                setSession(result)
                setPassword('')
                setConfirmPassword('')
              })
              .catch((cause: unknown) =>
                setError(cause instanceof Error ? cause.message : 'Account setup failed.'),
              )
              .finally(() => setIsSubmitting(false))
            return
          }
          void login(username, password)
            .then((result) => {
              setAccessToken(result.access_token)
              setSession(result)
              setPassword('')
            })
            .catch((cause: unknown) =>
              setError(cause instanceof Error ? cause.message : 'Sign-in failed.'),
            )
            .finally(() => setIsSubmitting(false))
        }}
      >
        <p className="eyebrow">EdgeFleet</p>
        <h1>{view === 'setup' ? 'Create account' : 'Sign in'}</h1>
        {view === 'setup' && (
          <p className="auth-description">Create the first administrator account for this project. Use at least 12 characters.</p>
        )}
        <label>
          Username
          <input
            autoComplete="username"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            required
          />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete={view === 'setup' ? 'new-password' : 'current-password'}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            minLength={view === 'setup' ? 12 : undefined}
            required
          />
        </label>
        {view === 'setup' && (
          <label>
            Confirm password
            <input
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              minLength={12}
              required
            />
          </label>
        )}
        {error && <div className="command-error" role="alert">{error}</div>}
        <button className="button button-primary" type="submit" disabled={isSubmitting}>
          {isSubmitting
            ? (view === 'setup' ? 'Creating account…' : 'Signing in…')
            : (view === 'setup' ? 'Create account' : 'Sign in')}
        </button>
        {view === 'login' && (
          <button
            className="auth-switch"
            type="button"
            onClick={() => {
              setError(null)
              setView('setup')
            }}
          >
            Create account
          </button>
        )}
        {view === 'setup' && (
          <button
            className="auth-switch"
            type="button"
            onClick={() => {
              setError(null)
              setView('login')
            }}
          >
            Back to sign in
          </button>
        )}
      </form>
    </main>
  )
}

export default App
