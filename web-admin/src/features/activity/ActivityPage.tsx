import { type FormEvent, useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'
import { adminApi } from '../../api/adminApi'
import { Badge, Listing, PageHeading, ReloadButton, displayDate, useCursorPage, uuidPattern } from '../../components/Listing'

const eventTypes = [
  'admin.login', 'admin.customer_created', 'admin.customer_locked',
  'admin.customer_unlocked', 'admin.customer_password_changed',
  'admin.subscription_changed', 'admin.subscription_renewed',
  'admin.plan_created', 'admin.plan_updated', 'admin.device_reset',
  'admin.device_limit_enforced', 'desktop.login', 'desktop.logout', 'device.replaced',
]

export function ActivityPage() {
  const [params] = useSearchParams()
  return <ActivityList key={params.toString()} subject={params.get('subject_user_id') ?? ''}
    eventType={params.get('event_type') ?? ''} />
}

function ActivityList({ subject, eventType }: { subject: string; eventType: string }) {
  const [, setSearchParams] = useSearchParams()
  const load = useCallback((cursor: string | null, signal: AbortSignal) => adminApi.activity({
    subject_user_id: subject || undefined, event_type: eventType || undefined, cursor, limit: 15,
  }, signal), [subject, eventType])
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
      <PageHeading title="Nhật ký" description="Tra cứu lịch sử đăng nhập và thao tác quản trị."
        actions={<ReloadButton reload={listing.reload} />} />
      <section className="table-card" aria-label="Danh sách nhật ký">
        <form className="filters" onSubmit={filter}>
          <label className="flex-grow">ID tài khoản<input name="subject_user_id" defaultValue={subject} pattern={uuidPattern} placeholder="UUID tài khoản" /></label>
          <label className="flex-grow">Loại sự kiện<input name="event_type" maxLength={64} defaultValue={eventType} list="event-types" placeholder="Ví dụ: desktop.login" />
            <datalist id="event-types">{eventTypes.map((event) => <option key={event} value={event} />)}</datalist>
          </label>
          <button className="button secondary" type="submit">Lọc</button>
        </form>
        <Listing listing={listing} empty="Không tìm thấy sự kiện.">
          <table>
            <thead><tr><th>Thời gian</th><th>Sự kiện</th><th>Tài khoản</th><th>Kết quả</th><th>Chi tiết</th></tr></thead>
            <tbody>{listing.items.map((activity) => (
              <tr key={activity.id}>
                <td>{displayDate(activity.created_at)}</td>
                <td><code>{activity.event_type}</code>{activity.reason_code && <span className="cell-meta">{activity.reason_code}</span>}</td>
                <td><span className="id-text">{activity.subject_user_id ?? '—'}</span></td>
                <td><Badge tone={activity.result === 'success' ? 'green' : 'red'}>{activity.result === 'success' ? 'Thành công' : 'Thất bại'}</Badge></td>
                <td><details className="log-details">
                  <summary>Xem</summary>
                  <dl><dt>Người thực hiện</dt><dd>{activity.actor_user_id ?? '—'}</dd>
                    <dt>Thiết bị</dt><dd>{activity.device_id ?? '—'}</dd>
                    <dt>Phiên</dt><dd>{activity.session_id ?? '—'}</dd></dl>
                  {Object.keys(activity.metadata).length > 0 && <pre>{JSON.stringify(activity.metadata, null, 2)}</pre>}
                </details></td>
              </tr>
            ))}</tbody>
          </table>
        </Listing>
      </section>
    </>
  )
}
