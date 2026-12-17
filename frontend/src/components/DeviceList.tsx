import type { DeviceWithStatus } from '../types'

interface DeviceListProps {
  devices: DeviceWithStatus[]
  selectedDeviceId: string | null
  onSelect: (deviceId: string) => void
}

function formatLastSeen(value: string | null): string {
  if (!value) return 'Never'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(new Date(value))
}

export function DeviceList({
  devices,
  selectedDeviceId,
  onSelect,
}: DeviceListProps) {
  if (devices.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-glyph" aria-hidden="true">
          ⌁
        </span>
        <h3>No devices discovered</h3>
        <p>
          Devices appear after registration or their first stored telemetry
          reading.
        </p>
      </div>
    )
  }

  return (
    <div className="device-table-wrap">
      <table className="device-table">
        <thead>
          <tr>
            <th>Device</th>
            <th>Latest distance</th>
            <th>Last seen</th>
            <th>Status</th>
            <th aria-label="Select device" />
          </tr>
        </thead>
        <tbody>
          {devices.map((device) => (
            <tr
              key={device.device_id}
              className={
                selectedDeviceId === device.device_id ? 'selected-row' : ''
              }
              onClick={() => onSelect(device.device_id)}
            >
              <td>
                <button
                  type="button"
                  className="device-name-button"
                >
                  <span className="device-avatar" aria-hidden="true">
                    {device.device_id.slice(0, 1).toUpperCase()}
                  </span>
                  <span>
                    <strong>{device.device_id}</strong>
                    <small>Telemetry node</small>
                  </span>
                </button>
              </td>
              <td>
                <span className="reading-number">
                  {device.latest_reading
                    ? device.latest_reading.distance.toLocaleString(undefined, {
                        maximumFractionDigits: 2,
                      })
                    : '—'}
                </span>
                {device.latest_reading && (
                  <span className="reading-unit">{device.latest_reading.unit}</span>
                )}
              </td>
              <td className="last-seen">{formatLastSeen(device.last_seen)}</td>
              <td>
                <span className={`status-pill status-${device.status}`}>
                  <span className="status-dot" />
                  {device.status}
                </span>
              </td>
              <td className="row-arrow" aria-hidden="true">
                ↗
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
