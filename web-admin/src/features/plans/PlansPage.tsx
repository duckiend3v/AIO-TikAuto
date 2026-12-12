import { Layers3, Pencil, Plus } from 'lucide-react'
import { useCallback, useState } from 'react'
import { type DevicePolicy, type Plan, type PlanInput, adminApi } from '../../api/adminApi'
import { Badge, Listing, PageHeading, ReloadButton, useCursorPage } from '../../components/Listing'
import { Modal } from '../../components/Modal'
import { useToast } from '../../components/Toast'

const policyNames: Record<DevicePolicy, string> = {
  reject_new: 'Từ chối thiết bị mới',
  replace_oldest: 'Thay thiết bị cũ nhất',
}

function parseFlags(value: string): Record<string, boolean> {
  let parsed: unknown
  try {
    parsed = JSON.parse(value)
  } catch {
    throw new Error('Cờ tính năng phải là JSON hợp lệ.')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) ||
      !Object.values(parsed).every((flag) => typeof flag === 'boolean')) {
    throw new Error('Cờ tính năng phải là một object có giá trị true hoặc false.')
  }
  return parsed as Record<string, boolean>
}

function PlanDialog({ plan, onClose, onSaved }: {
  plan?: Plan
  onClose: () => void
  onSaved: (created: boolean) => void
}) {
  return (
    <Modal title={plan ? 'Sửa gói cước' : 'Tạo gói cước'}
      description={plan ? 'Giảm giới hạn thiết bị sẽ thu hồi thiết bị vượt quota của khách đang dùng gói.' : undefined}
      submitLabel={plan ? 'Lưu thay đổi' : 'Tạo gói cước'}
      onClose={onClose}
      onSubmit={async (form) => {
        const input: PlanInput = {
          code: String(form.get('code')).trim(),
          name: String(form.get('name')).trim(),
          max_devices: Number(form.get('max_devices')),
          max_accounts: Number(form.get('max_accounts')),
          max_workers: Number(form.get('max_workers')),
          device_limit_policy: form.get('device_limit_policy') as DevicePolicy,
          feature_flags: parseFlags(String(form.get('feature_flags'))),
          is_active: form.has('is_active'),
        }
        if (plan) {
          const changed = Object.entries(input).filter(([key, value]) =>
            JSON.stringify(value) !== JSON.stringify(plan[key as keyof PlanInput]))
          if (changed.length === 0) throw new Error('Chưa có thay đổi để lưu.')
          await adminApi.updatePlan(plan.id, Object.fromEntries(changed))
        } else {
          await adminApi.createPlan(input)
        }
        onSaved(!plan)
      }}
    >
      <div className="field-grid two">
        <label>Mã gói<input name="code" defaultValue={plan?.code} maxLength={32} required /></label>
        <label>Tên gói<input name="name" defaultValue={plan?.name} maxLength={100} required /></label>
      </div>
      <div className="field-grid three">
        <label>Thiết bị tối đa<input name="max_devices" type="number" min={1} max={2147483647} defaultValue={plan?.max_devices ?? 1} required /></label>
        <label>Tài khoản tối đa<input name="max_accounts" type="number" min={0} max={2147483647} defaultValue={plan?.max_accounts ?? 20} required /></label>
        <label>Worker tối đa<input name="max_workers" type="number" min={0} max={2147483647} defaultValue={plan?.max_workers ?? 3} required /></label>
      </div>
      <label>Chính sách thiết bị
        <select name="device_limit_policy" defaultValue={plan?.device_limit_policy ?? 'reject_new'}>
          {Object.entries(policyNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <label>Cờ tính năng (JSON)
        <textarea name="feature_flags" rows={4} required spellCheck={false}
          defaultValue={JSON.stringify(plan?.feature_flags ?? {}, null, 2)} />
      </label>
      <label className="checkbox-label">
        <input name="is_active" type="checkbox" defaultChecked={plan?.is_active ?? true} />
        Gói đang hoạt động
      </label>
    </Modal>
  )
}

export function PlansPage() {
  const [editing, setEditing] = useState<Plan | 'new' | null>(null)
  const toast = useToast()
  const load = useCallback((cursor: string | null, signal: AbortSignal) =>
    adminApi.plans({ cursor, limit: 15 }, signal), [])
  const listing = useCursorPage(load)

  return (
    <>
      <PageHeading title="Gói cước" description="Thiết lập quota, chính sách thiết bị và tính năng của các gói."
        actions={<><ReloadButton reload={listing.reload} /><button className="button primary" onClick={() => setEditing('new')}><Plus size={18} /> Tạo gói cước</button></>} />
      <section className="table-card" aria-label="Danh sách gói cước">
        <Listing listing={listing} empty="Chưa có gói cước.">
          <table>
            <thead><tr><th>Gói cước</th><th>Thiết bị</th><th>Tài khoản</th><th>Worker</th><th>Chính sách thiết bị</th><th>Trạng thái</th><th className="text-right">Thao tác</th></tr></thead>
            <tbody>{listing.items.map((plan) => (
              <tr key={plan.id}>
                <td><div className="customer-cell"><span className="customer-avatar"><Layers3 size={18} /></span><div><strong>{plan.name}</strong><span className="cell-meta">{plan.code}</span></div></div></td>
                <td>{plan.max_devices}</td><td>{plan.max_accounts}</td><td>{plan.max_workers}</td>
                <td>{policyNames[plan.device_limit_policy]}</td>
                <td><Badge tone={plan.is_active ? 'green' : 'neutral'}>{plan.is_active ? 'Hoạt động' : 'Đã tắt'}</Badge></td>
                <td><div className="row-actions"><button className="icon-button" title="Sửa gói" aria-label={`Sửa gói ${plan.code}`} onClick={() => setEditing(plan)}><Pencil size={17} /></button></div></td>
              </tr>
            ))}</tbody>
          </table>
        </Listing>
      </section>
      {editing && <PlanDialog plan={editing === 'new' ? undefined : editing} onClose={() => setEditing(null)}
        onSaved={(created) => {
          if (created) listing.first()
          listing.reload()
          toast(created ? 'Đã tạo gói cước.' : 'Đã cập nhật gói cước.')
        }} />}
    </>
  )
}
