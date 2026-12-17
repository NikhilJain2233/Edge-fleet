import { useState } from 'react'
import type { FormEvent } from 'react'
import { registerDevice } from '../api'
import type { DeviceProvisionResponse } from '../types'

export function DeviceRegistration({
  onRegistered,
}: {
  onRegistered: () => void
}) {
  const [deviceId, setDeviceId] = useState('')
  const [name, setName] = useState('')
  const [provisioning, setProvisioning] =
    useState<DeviceProvisionResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError(null)
    setProvisioning(null)
    setIsSubmitting(true)
    try {
      setProvisioning(await registerDevice(deviceId, name))
      onRegistered()
      setDeviceId('')
      setName('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Device registration failed.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <section className="control-panel">
      <div className="section-overline">ADMINISTRATION</div>
      <h3>Register device</h3>
      <form className="registration-form" onSubmit={(event) => void submit(event)}>
        <label>
          Device ID
          <input
            value={deviceId}
            maxLength={255}
            onChange={(event) => setDeviceId(event.target.value)}
            required
          />
        </label>
        <label>
          Display name
          <input
            value={name}
            maxLength={255}
            onChange={(event) => setName(event.target.value)}
            required
          />
        </label>
        <button type="submit" disabled={isSubmitting}>
          {isSubmitting ? 'Registering…' : 'Register'}
        </button>
      </form>
      {error && <div className="command-error" role="alert">{error}</div>}
      {provisioning && (
        <div className="provisioning-token" role="status">
          <strong>One-time setup token — share securely</strong>
          <code>{provisioning.provisioning_token}</code>
          <span>Expires {new Date(provisioning.expires_at).toLocaleString()}</span>
          <button
            type="button"
            onClick={() =>
              void navigator.clipboard.writeText(provisioning.provisioning_token)
            }
          >
            Copy token
          </button>
        </div>
      )}
    </section>
  )
}
