import { createRoot } from 'react-dom/client'
import { useLayoutEffect } from 'react'
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router'
import { SessionProvider, useSession } from './lib/session'
import { Landing } from './pages/Landing'
import { Auth } from './pages/Auth'
import { ProfilePage } from './pages/Profile'
import { Shell, Workspace } from './pages/Workspace'
import './styles.css'
import './pages/chat.css'

function PageStart() {
  const { pathname } = useLocation()
  useLayoutEffect(() => {
    if (!window.location.hash) window.scrollTo({ top: 0, behavior: 'instant' })
  }, [pathname])
  return null
}

function Guard() {
  const { profile } = useSession()
  const { pathname } = useLocation()
  return profile ? <Outlet /> : <Navigate to="/login" state={{ from: pathname }} replace />
}

createRoot(document.getElementById('root')!).render(
  <BrowserRouter>
    <PageStart />
    <SessionProvider>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<Auth key="login" signup={false} />} />
        <Route path="/signup" element={<Auth key="signup" signup />} />
        <Route element={<Guard />}>
          <Route path="/workspace" element={<Workspace />} />
          <Route element={<Shell />}>
            <Route path="/profile" element={<ProfilePage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </SessionProvider>
  </BrowserRouter>,
)
