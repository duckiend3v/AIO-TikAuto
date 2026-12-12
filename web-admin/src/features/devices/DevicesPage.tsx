import { Monitor, RotateCcw } from 'lucide-react'
import { type FormEvent, useCallback, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { type Device, type DeviceStatus, adminApi } from '../../api/adminApi'
import { Badge, Listing, PageHeading, ReloadButton, displayDate, useCursorPage, uuidPattern } from '../../components/Listing'
import { Modal } from '../../components/Modal'
import { useToast } from '../../components/Toast'

export function DevicesPage() {
  const [searchParams] = useSearchParams()
  const user = searchParams.get('user_id') ?? ''
  const status = searchParams.get('status') ?? ''
  return <DeviceList key={searchParams.toString()} userId={user} status={status} />
}

function DeviceList({ userId, status }: { userId: string; status: string }) {
  const [, setSearchParams] = useSearchParams()
  const [resetting, setResetting] = useState<Device | null>(null)
  const toast = useToast()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => adminApi.devices({
    user_id: userId || undefined,
    status: status === 'registered' || status === 'revoked' ? status as DeviceStatus : undefined,
    cursor, limit: 15,
  }, signal), [userId, status])
  const listing = useCursorPage(load)

  function filter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const next = new URLSearchParams()
    for (const [key, value] of data) {
      if (String(value).trim()) next.set(key, String(value).trim())
    }
    listing.first()
    setSearchParams(next)
  }

  return (
    <>
      <PageHeading title="Thiết bị" description="Theo dõi thiết bị đã đăng ký và thu hồi quyền khi khách đổi máy."
        actions={<ReloadButton reload={listing.reload} />} />
      <section className="table-card" aria-label="Danh sách thiết bị">
        <form className="filters" onSubmit={filter}>
          <label className="flex-grow">ID khách hàng<input name="user_id" defaultValue={userId} pattern={uuidPattern} placeholder="UUID khách hàng" /></label>
          <label>Trạng thái<select name="status" defaultValue={status}>
            <option value="">Tất cả trạng thái</option><option value="registered">Đã đăng ký</option><option value="revoked">Đã thu hồi</option>
          </select></label>
          <button className="button secondary" type="submit">Lọc</button>
        </form>
        <Listing listing={listing} empty="Không tìm thấy thiết bị.">
          <table>
            <thead><tr><th>Thiết bị</th><th>Đăng ký lúc</th><th>Hoạt động cuối</th><th>Trạng thái</th><th className="text-right">Thao tác</th></tr></thead>
            <tbody>{listing.items.map((device) => (
              <tr key={device.id}>
                <td><div className="customer-cell"><span className="customer-avatar"><Monitor size={18} /></span><div><strong>{device.label}</strong>
                  <Link to={`/activity?subject_user_id=${device.user_id}`} className="cell-meta table-link" title="Xem nhật ký khách hàng">{device.user_id}</Link>
                </div></div></td>
                <td>{displayDate(device.registered_at)}</td><td>{displayDate(device.last_seen_at)}</td>
                <td>{device.status === 'revoked' ? <Badge tone="red">Đã thu hồi</Badge>
                  : <Badge dot tone={device.is_online ? 'green' : 'neutral'}>{device.is_online ? 'Online' : 'Offline'}</Badge>}</td>
                <td><div className="row-actions"><button className="button secondary small" disabled={device.status === 'revoked'}
                  onClick={() => setResetting(device)}><RotateCcw size={15} /> Reset HWID</button></div></td>
              </tr>
            ))}</tbody>
          </table>
        </Listing>
      </section>
      {resetting && <Modal danger title="Reset HWID" description={`Hủy đăng ký ${resetting.label} và thu hồi các phiên Desktop trên thiết bị này.`}
        onClose={() => setResetting(null)} submitLabel="Reset HWID"
        onSubmit={async (data) => {
          const result = await adminApi.resetDevice(resetting.id, String(data.get('reason')).trim())
          toast(result.revoked_devices || result.revoked_sessions
            ? `Đã thu hồi ${result.revoked_devices} thiết bị và ${result.revoked_sessions} phiên.`
            : 'Thiết bị đã được thu hồi.')
          listing.reload()
        }}>
        <label>Lý do (không bắt buộc)<textarea name="reason" rows={3} maxLength={500} /></label>
      </Modal>}
    </>
  )
}
