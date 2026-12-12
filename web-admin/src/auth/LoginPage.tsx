import { Eye, EyeOff, LoaderCircle, LockKeyhole, ShieldCheck } from 'lucide-react'
import { type FormEvent, useState } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { errorMessage } from '../api/client'
import { Brand } from '../components/Layout'
import { useAuth } from './AuthContext'

export function LoginPage() {
  const { session, login } = useAuth()
  const location = useLocation()
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  if (session) return <Navigate to={location.state?.from ?? '/customers'} replace />

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setError('')
    setBusy(true)
    try {
      await login(String(form.get('identifier')), String(form.get('password')))
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login-shell">
      <div className="login-panel">
        <Brand />
        <div className="login-illustration" aria-hidden="true">
          <div className="orbit orbit-outer" /><div className="orbit orbit-inner" />
          <div className="illustration-shield"><ShieldCheck size={76} strokeWidth={1.25} /></div>
          <div className="orbit-point point-one" /><div className="orbit-point point-two" />
        </div>
      </div>
      <section className="login-content" aria-labelledby="login-title">
        <form onSubmit={submit} className="login-form">
          <span className="login-icon"><LockKeyhole size={24} aria-hidden="true" /></span>
          <div>
            <h1 id="login-title">Đăng nhập quản trị</h1>
            <p>Dùng tài khoản quản trị AIO-TikAuto để tiếp tục.</p>
          </div>
          <label>
            Tên đăng nhập hoặc email
            <input name="identifier" autoComplete="username" required maxLength={254} autoFocus />
          </label>
          <div className="grid gap-1.5">
            <label htmlFor="admin-password">Mật khẩu</label>
            <div className="password-input">
              <input id="admin-password" name="password" type={showPassword ? 'text' : 'password'} autoComplete="current-password" required maxLength={1024} />
              <button type="button" className="icon-button" onClick={() => setShowPassword(!showPassword)}
                aria-label={showPassword ? 'Ẩn mật khẩu' : 'Hiện mật khẩu'}>
                {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          </div>
          {error && <p className="form-error" role="alert">{error}</p>}
          <button className="button primary" disabled={busy} type="submit">
            {busy && <LoaderCircle size={18} className="animate-spin" />} {busy ? 'Đang đăng nhập' : 'Đăng nhập'}
          </button>
        </form>
      </section>
    </main>
  )
}
