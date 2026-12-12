import { Activity, AudioLines, Layers3, LogOut, Monitor, ShieldCheck, UsersRound } from 'lucide-react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

const navigation = [
  { to: '/customers', title: 'Khách hàng', icon: UsersRound },
  { to: '/plans', title: 'Gói cước', icon: Layers3 },
  { to: '/devices', title: 'Thiết bị', icon: Monitor },
  { to: '/activity', title: 'Nhật ký', icon: Activity },
]

export function Brand() {
  return (
    <div className="brand">
      <span className="brand-icon"><AudioLines size={24} strokeWidth={2.4} aria-hidden="true" /></span>
      <div><strong>AIO-TikAuto</strong><span>Quản trị hệ thống</span></div>
    </div>
  )
}

export function Layout() {
  const { session, logout } = useAuth()
  const { pathname } = useLocation()
  const current = navigation.find((item) => item.to === pathname)
  const username = session?.admin.username ?? ''

  return (
    <div className="shell">
      <a className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-3" href="#main-content">
        Bỏ qua điều hướng
      </a>
      <aside className="sidebar">
        <Brand />
        <nav aria-label="Điều hướng chính">
          {navigation.map(({ to, title, icon: Icon }) => (
            <NavLink to={to} key={to} className={({ isActive }) => `nav-item${isActive ? ' nav-active' : ''}`}>
              <Icon size={19} aria-hidden="true" /> <span>{title}</span>
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <div className="breadcrumb">
            <span>Quản trị</span><span aria-hidden="true">/</span><strong>{current?.title}</strong>
          </div>
          <div className="admin-area">
            <div className="admin-avatar" aria-hidden="true"><ShieldCheck size={19} /></div>
            <div className="admin-identity"><strong>{username}</strong><span>Quản trị viên</span></div>
            <button className="icon-button" onClick={logout} type="button" title="Đăng xuất" aria-label="Đăng xuất">
              <LogOut size={19} />
            </button>
          </div>
        </header>
        <main id="main-content" className="main-content"><Outlet /></main>
      </div>
    </div>
  )
}
