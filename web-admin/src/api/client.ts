import { getSession, setSession } from '../auth/session'

export interface ApiErrorInfo {
  code: string
  message: string
  details: Record<string, unknown>
}

export class ApiError extends Error {
  constructor(public status: number, public info: ApiErrorInfo) {
    super(info.message)
    this.name = 'ApiError'
  }
}

const messages: Record<string, string> = {
  INVALID_CREDENTIALS: 'Tên đăng nhập hoặc mật khẩu không đúng.',
  ACCOUNT_LOCKED: 'Tài khoản đã bị khóa.',
  ADMIN_REQUIRED: 'Tài khoản này không có quyền quản trị.',
  ADMIN_TOKEN_INVALID: 'Phiên đăng nhập không còn hợp lệ.',
  ACCESS_TOKEN_EXPIRED: 'Phiên đăng nhập đã hết hạn.',
  CUSTOMER_NOT_FOUND: 'Không tìm thấy khách hàng.',
  CUSTOMER_ALREADY_EXISTS: 'Tên đăng nhập hoặc email đã được sử dụng.',
  PLAN_NOT_FOUND: 'Không tìm thấy gói cước.',
  PLAN_ALREADY_EXISTS: 'Mã gói cước đã được sử dụng.',
  PLAN_INACTIVE: 'Gói cước đang ngừng hoạt động.',
  DEVICE_NOT_FOUND: 'Không tìm thấy thiết bị.',
  INVALID_EXPIRY: 'Hạn sử dụng phải nằm trong tương lai và sau ngày bắt đầu.',
  INVALID_CURSOR: 'Trang này không còn khả dụng. Hãy quay lại trang đầu.',
  VALIDATION_ERROR: 'Dữ liệu không hợp lệ. Vui lòng kiểm tra các trường đã nhập.',
  SERVICE_UNAVAILABLE: 'Máy chủ tạm thời không khả dụng.',
  INTERNAL_ERROR: 'Máy chủ không thể hoàn tất yêu cầu.',
}

export function errorMessage(error: unknown) {
  if (error instanceof ApiError) {
    return messages[error.info.code] ?? error.message
  }
  return error instanceof Error ? error.message : 'Đã xảy ra lỗi.'
}

type Query = Record<string, string | number | boolean | null | undefined>
interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH'
  query?: Query
  body?: unknown
  anonymous?: boolean
  signal?: AbortSignal
}

const apiBase = (import.meta.env.VITE_API_BASE_URL?.trim() || 'http://127.0.0.1:8000')
  .replace(/\/+$/, '')

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const url = new URL(`${apiBase}/api/v1/admin${path}`)
  for (const [key, value] of Object.entries(options.query ?? {})) {
    if (value !== undefined && value !== null && value !== '') {
      url.searchParams.set(key, String(value))
    }
  }

  const token = options.anonymous ? undefined : getSession()?.token
  const headers = new Headers({ Accept: 'application/json' })
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (options.body !== undefined) headers.set('Content-Type', 'application/json')

  let response: Response
  try {
    response = await fetch(url, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    })
  } catch (error) {
    if (options.signal?.aborted) throw error
    throw new ApiError(0, {
      code: 'NETWORK_ERROR',
      message: 'Không thể kết nối với Backend. Hãy kiểm tra địa chỉ API và máy chủ.',
      details: {},
    })
  }

  if (!response.ok) {
    // A delayed response from an old request must not invalidate a newer login.
    if (token && (response.status === 401 || response.status === 403) && getSession()?.token === token) {
      setSession(null)
    }
    const payload = await response.json().catch(() => null)
    const info = payload?.error
    throw new ApiError(response.status, {
      code: typeof info?.code === 'string' ? info.code : 'HTTP_ERROR',
      message: typeof info?.message === 'string' ? info.message : `Yêu cầu thất bại (HTTP ${response.status}).`,
      details: info?.details && typeof info.details === 'object' ? info.details : {},
    })
  }

  return response.json() as Promise<T>
}
