import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './auth/AuthContext'
import { LoginPage } from './auth/LoginPage'
import { Layout } from './components/Layout'
import { ToastProvider } from './components/Toast'
import { ActivityPage } from './features/activity/ActivityPage'
import { CustomersPage } from './features/customers/CustomersPage'
import { DevicesPage } from './features/devices/DevicesPage'
import { PlansPage } from './features/plans/PlansPage'
import './styles.css'

function RequireAuth() {
  const { session } = useAuth()
  const { pathname, search } = useLocation()
  return session ? <Outlet /> : <Navigate to="/login" replace state={{ from: pathname + search }} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <ToastProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route element={<RequireAuth />}>
              <Route element={<Layout />}>
                <Route path="/customers" element={<CustomersPage />} />
                <Route path="/plans" element={<PlansPage />} />
                <Route path="/devices" element={<DevicesPage />} />
                <Route path="/activity" element={<ActivityPage />} />
              </Route>
            </Route>
            <Route path="*" element={<Navigate to="/customers" replace />} />
          </Routes>
        </ToastProvider>
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
)
