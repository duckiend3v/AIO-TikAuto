import type { AdminIdentity } from '../auth/session'
import { request } from './client'

export type CustomerStatus = 'active' | 'locked'
export type DeviceStatus = 'registered' | 'revoked'
export type DevicePolicy = 'reject_new' | 'replace_oldest'
export interface Page<T> { items: T[]; next_cursor: string | null }
interface Paging { cursor?: string | null; limit?: number }
export interface CustomerFilters { q?: string; status?: CustomerStatus; online?: boolean }
export interface DeviceFilters { user_id?: string; status?: DeviceStatus }
export interface ActivityFilters { subject_user_id?: string; event_type?: string }

export interface SubscriptionInput { plan_code: string; expires_at: string }
export interface Subscription extends SubscriptionInput {
  id: string
  starts_at: string
  status: 'active' | 'expired' | 'scheduled' | 'inactive'
}

export interface Customer {
  id: string
  username: string
  email: string
  status: CustomerStatus
  is_online: boolean
  last_seen_at: string | null
  subscription: Subscription | null
  created_at: string
}

export interface CustomerInput {
  username: string
  email: string
  password: string
  subscription?: SubscriptionInput
}

export interface CustomerPatch { status?: CustomerStatus; new_password?: string }

export interface PlanInput {
  code: string
  name: string
  max_devices: number
  max_accounts: number
  max_workers: number
  device_limit_policy: DevicePolicy
  feature_flags: Record<string, boolean>
  is_active: boolean
}

export interface Plan extends PlanInput { id: string; created_at: string }

export interface Device {
  id: string
  user_id: string
  label: string
  status: DeviceStatus
  is_online: boolean
  registered_at: string
  last_seen_at: string | null
  revoked_at: string | null
}

export interface Activity {
  id: string
  actor_user_id: string | null
  subject_user_id: string | null
  device_id: string | null
  session_id: string | null
  event_type: string
  result: 'success' | 'failure'
  reason_code: string | null
  metadata: Record<string, unknown>
  created_at: string
}

interface LoginResponse {
  admin: AdminIdentity
  access_token: string
  token_type: 'Bearer'
  expires_in: number
}

interface ResetResponse { revoked_devices: number; revoked_sessions: number }

export const adminApi = {
  login: (identifier: string, password: string) =>
    request<LoginResponse>('/auth/login', {
      method: 'POST', anonymous: true, body: { identifier, password },
    }),
  customers: (query: CustomerFilters & Paging, signal?: AbortSignal) =>
    request<Page<Customer>>('/customers', { query: { ...query }, signal }),
  createCustomer: (body: CustomerInput) =>
    request<Customer>('/customers', { method: 'POST', body }),
  updateCustomer: (id: string, body: CustomerPatch) =>
    request<Customer>(`/customers/${id}`, { method: 'PATCH', body }),
  setSubscription: (id: string, body: SubscriptionInput) =>
    request<Subscription>(`/customers/${id}/subscriptions`, { method: 'POST', body }),
  plans: (query: Paging = {}, signal?: AbortSignal) =>
    request<Page<Plan>>('/plans', { query: { ...query }, signal }),
  createPlan: (body: PlanInput) =>
    request<Plan>('/plans', { method: 'POST', body }),
  updatePlan: (id: string, body: Partial<PlanInput>) =>
    request<Plan>(`/plans/${id}`, { method: 'PATCH', body }),
  devices: (query: DeviceFilters & Paging, signal?: AbortSignal) =>
    request<Page<Device>>('/devices', { query: { ...query }, signal }),
  resetDevice: (id: string, reason: string) =>
    request<ResetResponse>(`/devices/${id}/reset`, {
      method: 'POST', body: reason ? { reason } : {},
    }),
  activity: (query: ActivityFilters & Paging, signal?: AbortSignal) =>
    request<Page<Activity>>('/activity-logs', { query: { ...query }, signal }),
}

export async function loadPlans(signal: AbortSignal): Promise<Plan[]> {
  const plans: Plan[] = []
  let cursor: string | null = null
  do {
    const page = await adminApi.plans({ cursor, limit: 100 }, signal)
    plans.push(...page.items)
    cursor = page.next_cursor
  } while (cursor)
  return plans
}
