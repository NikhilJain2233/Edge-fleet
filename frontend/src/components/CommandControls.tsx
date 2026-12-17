import { useEffect, useState } from 'react'
import { fetchCommand, sendDeviceCommand } from '../api'
import type { CommandRecord, DeviceWithStatus } from '../types'

interface CommandControlsProps {
  device: DeviceWithStatus
  role: 'Admin' | 'Operator' | 'Viewer'
}

function isPending(status: CommandRecord['status']): boolean {
  return ['CREATED', 'PUBLISHED', 'RECEIVED', 'EXECUTING'].includes(status)
}

export function CommandControls({ device, role }: CommandControlsProps) {
  const [command, setCommand] = useState<CommandRecord | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isSending, setIsSending] = useState(false)
  const [intervalMs, setIntervalMs] = useState('5000')
  const [ssid, setSsid] = useState(device.current_ssid ?? '')
  const [wifiPassword, setWifiPassword] = useState('')

  useEffect(() => {
    if (!command || !isPending(command.status)) return

    let active = true
    const timer = window.setInterval(() => {
      void fetchCommand(command.command_id)
        .then((updated) => {
          if (active) setCommand(updated)
        })
        .catch((cause: unknown) => {
          if (active) {
            setError(
              cause instanceof Error
                ? cause.message
                : 'Unable to refresh command status.',
            )
          }
        })
    }, 1500)

    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [command])

  const issue = async (
    action: string,
    payload: Record<string, unknown> = {},
  ) => {
    setIsSending(true)
    setError(null)
    try {
      const created = await sendDeviceCommand(device.device_id, action, payload)
      setCommand(created)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Command was rejected.')
    } finally {
      setIsSending(false)
    }
  }

  return (
    <section className="control-panel" aria-label="Device commands">
      <div className="control-heading">
        <div>
          <div className="section-overline">ALLOWLISTED COMMANDS</div>
          <h3>Device control</h3>
        </div>
        {role === 'Viewer' && <span className="muted-label">VIEW ONLY</span>}
      </div>

      {role !== 'Viewer' ? (
        <div className="command-actions">
          <button
            type="button"
            disabled={isSending}
            onClick={() => void issue('led', { state: 'ON' })}
          >
            LED on
          </button>
          <button
            type="button"
            disabled={isSending}
            onClick={() => void issue('led', { state: 'OFF' })}
          >
            LED off
          </button>
          <form
            onSubmit={(event) => {
              event.preventDefault()
              void issue('set_interval', { interval_ms: Number(intervalMs) })
            }}
          >
            <label>
              Telemetry interval (ms)
              <input
                type="number"
                min="1000"
                max="3600000"
                step="1000"
                value={intervalMs}
                onChange={(event) => setIntervalMs(event.target.value)}
              />
            </label>
            <button type="submit" disabled={isSending}>
              Apply interval
            </button>
          </form>
          {role === 'Admin' && (
            <>
              <button
                type="button"
                disabled={isSending}
                onClick={() => void issue('restart')}
              >
                Restart device
              </button>
              <form
                onSubmit={(event) => {
                  event.preventDefault()
                  void issue('configure_wifi', {
                    ssid,
                    password: wifiPassword,
                  }).finally(() => setWifiPassword(''))
                }}
              >
                <label>
                  Wi-Fi network name
                  <input
                    value={ssid}
                    maxLength={32}
                    onChange={(event) => setSsid(event.target.value)}
                    required
                  />
                </label>
                <label>
                  New Wi-Fi password
                  <input
                    type="password"
                    value={wifiPassword}
                    minLength={8}
                    maxLength={63}
                    autoComplete="new-password"
                    onChange={(event) => setWifiPassword(event.target.value)}
                    required
                  />
                </label>
                <button type="submit" disabled={isSending}>
                  Configure Wi-Fi
                </button>
                <small>Password is sent once and is never shown in history.</small>
              </form>
            </>
          )}
        </div>
      ) : (
        <p className="muted-label">Your role can view device data only.</p>
      )}

      {error && <div className="command-error" role="alert">{error}</div>}
      {command && (
        <div className="command-result" role="status">
          <strong>{command.action}</strong>
          <span>{command.status}</span>
          <code>{command.command_id}</code>
          {command.failure_reason && <small>{command.failure_reason}</small>}
        </div>
      )}
    </section>
  )
}
