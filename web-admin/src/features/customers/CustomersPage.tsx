import { CalendarPlus, KeyRound, Layers3, LockKeyhole, LockKeyholeOpen, Monitor, Plus, Search } from 'lucide-react'
import { type FormEvent, useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { type Customer, type CustomerFilters, type CustomerStatus, type Plan, adminApi, loadPlans } from '../../api/adminApi'
import { errorMessage } from '../../api/client'
import { Badge, Listing, PageHeading, ReloadButton, displayDate, localDateInput, readExpiry, suggestedExpiry, useCursorPage } from '../../components/Listing'
import { Modal } from '../../components/Modal'
import { useToast } from '../../components/Toast'

type Action = { kind: 'create' } | {
  kind: 'renew' | 'plan' | 'status' | 'password'
  customer: Customer
}

function CustomerDialog({ action, onClose, onSaved }: {
  action: Action
  onClose: () => void
  onSaved: (message: string, created?: boolean) => void
}) {
  const [plans, setPlans] = useState<Plan[]>([])
  const [plansError, setPlansError] = useState('')
  const [loadingPlans, setLoadingPlans] = useState(false)
  const [selectedPlan, setSelectedPlan] = useState('')
  const needsPlans = action.kind === 'create' || action.kind === 'plan'

  useEffect(() => {
    if (!needsPlans) return
    const controller = new AbortController()
    setLoadingPlans(true)
    loadPlans(controller.signal).then(
      (items) => { if (!controller.signal.aborted) setPlans(items.filter((plan) => plan.is_active)) },
      (cause: unknown) => { if (!controller.signal.aborted) setPlansError(errorMessage(cause)) },
    ).finally(() => { if (!controller.signal.aborted) setLoadingPlans(false) })
    return () => controller.abort()
  }, [needsPlans])

  if (action.kind === 'status') {
    const { customer } = action
    const lock = customer.status === 'active'
    return (
      <Modal title={lock ? 'Khóa tài khoản' : 'Mở khóa tài khoản'}
        description={lock
          ? `Khóa ${customer.username} sẽ thu hồi các phiên Desktop đang chạy.`
          : `${customer.username} có thể đăng nhập lại sau khi mở khóa.`}
        danger={lock} onClose={onClose} submitLabel={lock ? 'Khóa tài khoản' : 'Mở khóa'}
        onSubmit={async () => {
          await adminApi.updateCustomer(customer.id, { status: lock ? 'locked' : 'active' })
          onSaved(lock ? 'Đã khóa tài khoản.' : 'Đã mở khóa tài khoản.')
        }}
      />
    )
  }

  if (action.kind === 'password') {
    return (
      <Modal title="Đổi mật khẩu" description={`Các phiên Desktop của ${action.customer.username} sẽ bị thu hồi.`}
        onClose={onClose} submitLabel="Đổi mật khẩu" onSubmit={async (data) => {
          const password = String(data.get('password'))
          if (password !== data.get('confirmation')) throw new Error('Hai mật khẩu không khớp.')
          await adminApi.updateCustomer(action.customer.id, { new_password: password })
          onSaved('Đã đổi mật khẩu và thu hồi các phiên cũ.')
        }}
      >
        <label>Mật khẩu mới<input type="password" name="password" required maxLength={1024} autoComplete="new-password" /></label>
        <label>Nhập lại mật khẩu<input type="password" name="confirmation" required maxLength={1024} autoComplete="new-password" /></label>
      </Modal>
    )
  }

  const creating = action.kind === 'create'
  const renewing = action.kind === 'renew'
  const current = creating ? null : action.customer.subscription
  const choices = plans.filter((plan) => creating || plan.code !== current?.plan_code)
  const offerPlan = !renewing
  const showExpiry = !creating || Boolean(selectedPlan)
  const title = creating ? 'Tạo khách hàng' : renewing ? 'Gia hạn sử dụng' : current ? 'Đổi gói cước' : 'Gán gói cước'
  const expiry = !creating && !renewing && current && Date.parse(current.expires_at) > Date.now()
    ? current.expires_at : undefined
  const formExpiry = expiry ? new Date(expiry) : null

  return (
    <Modal title={title} description={creating ? undefined : action.customer.username}
      onClose={onClose} submitLabel={creating ? 'Tạo tài khoản' : 'Lưu thay đổi'}
      onSubmit={async (data) => {
        const code = renewing ? current?.plan_code : String(data.get('plan_code') ?? '')
        if (!creating && !code) throw new Error('Hãy chọn một gói cước đang hoạt động.')
        const subscription = code ? { plan_code: code, expires_at: readExpiry(String(data.get('expires_at'))) } : undefined
        if (action.kind === 'create') {
          await adminApi.createCustomer({
            username: String(data.get('username')).trim(),
            email: String(data.get('email')).trim(),
            password: String(data.get('password')),
            ...(subscription && { subscription }),
          })
          onSaved('Đã tạo tài khoản khách hàng.', true)
        } else if (subscription) {
          await adminApi.setSubscription(action.customer.id, subscription)
          onSaved(renewing ? 'Đã gia hạn thuê bao.' : 'Đã cập nhật gói cước.')
        }
      }}
    >
      {creating && <>
        <label>Tên đăng nhập<input name="username" required maxLength={64} /></label>
        <label>Email<input type="email" name="email" required maxLength={254} /></label>
        <label>Mật khẩu ban đầu<input name="password" type="password" required maxLength={1024} autoComplete="new-password" /></label>
      </>}
      {renewing && current && <p className="form-note">Gói {current.plan_code} · Hết hạn {displayDate(current.expires_at)}</p>}
      {offerPlan && <label>
        Gói cước
        <select name="plan_code" value={selectedPlan} onChange={(event) => setSelectedPlan(event.target.value)} required={!creating}>
          <option value="">{loadingPlans ? 'Đang tải gói cước' : creating ? 'Gán gói sau' : 'Chọn gói cước'}</option>
          {choices.map((plan) => <option key={plan.id} value={plan.code}>{plan.code} · {plan.name}</option>)}
        </select>
      </label>}
      {offerPlan && plansError && <p className="form-error">{plansError}</p>}
      {offerPlan && !creating && !loadingPlans && !plansError && choices.length === 0 &&
        <p className="form-note">Chưa có gói cước khác đang hoạt động.</p>}
      {showExpiry && <label>Hạn sử dụng
        <input type="datetime-local" name="expires_at" required
          defaultValue={formExpiry ? localDateInput(formExpiry) : suggestedExpiry(renewing ? current?.expires_at : undefined)} />
      </label>}
    </Modal>
  )
}

export function CustomersPage() {
  const [filters, setFilters] = useState<CustomerFilters>({})
  const [action, setAction] = useState<Action | null>(null)
  const toast = useToast()
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    adminApi.customers({ ...filters, cursor, limit: 15 }, signal), [filters])
  const listing = useCursorPage(load)

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const online = String(data.get('online'))
    listing.first()
    setFilters({
      q: String(data.get('q')).trim() || undefined,
      status: (data.get('status') || undefined) as CustomerStatus | undefined,
      online: online ? online === 'true' : undefined,
    })
  }

  return (
    <>
      <PageHeading title="Khách hàng" description="Quản lý tài khoản, thuê bao và quyền truy cập Desktop."
        actions={<><ReloadButton reload={listing.reload} /><button className="button primary" onClick={() => setAction({ kind: 'create' })}><Plus size={18} /> Tạo khách hàng</button></>} />
      <section className="table-card" aria-label="Danh sách khách hàng">
        <form className="filters" onSubmit={applyFilters}>
          <label className="filter-search flex-grow">Tìm khách hàng
            <div className="input-with-icon"><Search size={17} aria-hidden="true" /><input name="q" placeholder="Tên đăng nhập hoặc email" maxLength={254} /></div>
          </label>
          <label>Trạng thái<select name="status"><option value="">Tất cả trạng thái</option><option value="active">Active</option><option value="locked">Locked</option></select></label>
          <label>Kết nối<select name="online"><option value="">Tất cả kết nối</option><option value="true">Online</option><option value="false">Offline</option></select></label>
          <button className="button secondary" type="submit">Lọc</button>
        </form>
        <Listing listing={listing} empty="Không tìm thấy khách hàng.">
          <table>
            <thead><tr><th>Khách hàng</th><th>Gói cước</th><th>Hạn sử dụng</th><th>Trạng thái</th><th>Kết nối</th><th className="text-right">Thao tác</th></tr></thead>
            <tbody>{listing.items.map((customer) => {
              const locked = customer.status === 'locked'
              const LockIcon = locked ? LockKeyholeOpen : LockKeyhole
              return (
                <tr key={customer.id}>
                  <td><div className="customer-cell"><span className="customer-avatar">{customer.username.slice(0, 2).toUpperCase()}</span><div><strong>{customer.username}</strong><span className="cell-meta">{customer.email}</span></div></div></td>
                  <td>{customer.subscription ? <Badge tone="purple">{customer.subscription.plan_code}</Badge> : <span className="muted">Chưa gán</span>}</td>
                  <td><div>{displayDate(customer.subscription?.expires_at)}</div>
                    {customer.subscription?.status === 'expired' && <span className="cell-meta text-red-700">Đã hết hạn</span>}</td>
                  <td><Badge tone={locked ? 'red' : 'green'}>{locked ? 'Locked' : 'Active'}</Badge></td>
                  <td><Badge dot tone={customer.is_online ? 'green' : 'neutral'}>{customer.is_online ? 'Online' : 'Offline'}</Badge></td>
                  <td><div className="row-actions">
                    <button className="icon-button" title="Gia hạn" aria-label={`Gia hạn ${customer.username}`} disabled={!customer.subscription} onClick={() => setAction({ kind: 'renew', customer })}><CalendarPlus size={17} /></button>
                    <button className="icon-button" title="Đổi gói" aria-label={`Đổi gói ${customer.username}`} onClick={() => setAction({ kind: 'plan', customer })}><Layers3 size={17} /></button>
                    <button className="icon-button" title="Đổi mật khẩu" aria-label={`Đổi mật khẩu ${customer.username}`} onClick={() => setAction({ kind: 'password', customer })}><KeyRound size={17} /></button>
                    <button className={`icon-button${locked ? '' : ' icon-danger'}`} title={locked ? 'Mở khóa' : 'Khóa'} aria-label={`${locked ? 'Mở khóa' : 'Khóa'} ${customer.username}`} onClick={() => setAction({ kind: 'status', customer })}><LockIcon size={17} /></button>
                    <Link className="icon-button" title="Xem thiết bị" aria-label={`Thiết bị của ${customer.username}`} to={`/devices?user_id=${customer.id}`}><Monitor size={17} /></Link>
                  </div></td>
                </tr>
              )
            })}</tbody>
          </table>
        </Listing>
      </section>
      {action && <CustomerDialog action={action} onClose={() => setAction(null)}
        onSaved={(message, created) => {
          if (created) listing.first()
          listing.reload()
          toast(message)
        }} />}
    </>
  )
}
