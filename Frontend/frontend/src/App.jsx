import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext'
import { NotificationProvider } from './context/NotificationContext'
import MainLayout from './layouts/MainLayout'
import AccountPage from './pages/AccountPage'
import AdminPage from './pages/AdminPage'
import AutonomyPage from './pages/AutonomyPage'
import ForgotPasswordPage from './pages/ForgotPasswordPage'
import LoginPage from './pages/LoginPage'
import NewTicketPage from './pages/NewTicketPage'
import NotFoundPage from './pages/NotFoundPage'
import OverviewPage from './pages/OverviewPage'
import ResetPasswordPage from './pages/ResetPasswordPage'
import SignupPage from './pages/SignupPage'
import TicketDetailPage from './pages/TicketDetailPage'
import TicketsPage from './pages/TicketsPage'

function RequireLogin() {
  const { user, loggedOut } = useAuth()
  const { pathname, search } = useLocation()
  if (user) return <MainLayout />
  // After a deliberate logout the next person may have another role, so they start at the front page.
  return <Navigate to="/login" replace state={loggedOut ? null : { from: pathname + search }} />
}

/** Signing in re-renders this guard, which then sends the person to the page they asked for. */
function GuestsOnly() {
  const { user } = useAuth()
  const from = useLocation().state?.from ?? '/'
  return user ? <Navigate to={from} replace /> : <Outlet />
}

function RequireRole({ roles }) {
  return roles.includes(useAuth().user.role) ? <Outlet /> : <NotFoundPage />
}

function Home() {
  return useAuth().isStaff ? <OverviewPage /> : <Navigate to="/tickets" replace />
}

export default function App() {
  return (
    <NotificationProvider>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            <Route element={<GuestsOnly />}>
              <Route path="/login" element={<LoginPage />} />
              <Route path="/signup" element={<SignupPage />} />
              <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            </Route>
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route element={<RequireLogin />}>
              <Route index element={<Home />} />
              <Route path="/account" element={<AccountPage />} />
              <Route path="/tickets" element={<TicketsPage />} />
              <Route path="/tickets/new" element={<NewTicketPage />} />
              <Route path="/tickets/:id" element={<TicketDetailPage />} />
              <Route element={<RequireRole roles={['moderator', 'admin']} />}>
                <Route path="/autonomy" element={<AutonomyPage />} />
              </Route>
              <Route element={<RequireRole roles={['admin']} />}>
                <Route path="/admin" element={<AdminPage />} />
              </Route>
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </NotificationProvider>
  )
}
