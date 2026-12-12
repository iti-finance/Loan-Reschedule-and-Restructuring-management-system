import { Alert, Box, Button, CircularProgress } from '@mui/material';
import { Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { ReactElement } from 'react';
import { useAuth } from './auth/AuthContext';
import Layout from './components/Layout';
import LoginPage from './pages/LoginPage';
import ChangePasswordPage from './pages/ChangePasswordPage';
import ForgotPasswordPage from './pages/ForgotPasswordPage';
import ResetPasswordPage from './pages/ResetPasswordPage';
import RequestAccessPage from './pages/RequestAccessPage';
import DashboardPage from './pages/DashboardPage';
import LoansPage from './pages/LoansPage';
import LoanFormPage from './pages/LoanFormPage';
import LoanDetailPage from './pages/LoanDetailPage';
import BulkUploadPage from './pages/BulkUploadPage';
import SimulatorPage from './pages/SimulatorPage';
import BulkSimulatorPage from './pages/BulkSimulatorPage';
import BulkSimulationsPage from './pages/BulkSimulationsPage';
import BulkSimulationDetailPage from './pages/BulkSimulationDetailPage';
import SimulationsPage from './pages/SimulationsPage';
import SimulationDetailPage from './pages/SimulationDetailPage';
import SchemesPage from './pages/SchemesPage';
import UsersPage from './pages/UsersPage';
import ReportsPage from './pages/ReportsPage';
import RepaymentSchedulesPage from './pages/RepaymentSchedulesPage';
import AuditPage from './pages/AuditPage';
import SettingsPage from './pages/SettingsPage';
import NotAuthorised from './pages/NotAuthorised';

function Protected({ children, permission }: { children: ReactElement; permission?: string }) {
  const { user, loading, serverDown, refresh, can, mustChangePassword } = useAuth();
  const location = useLocation();
  if (loading)
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', height: '100vh' }}>
        <CircularProgress />
      </Box>
    );
  if (serverDown)
    return (
      <Box sx={{ display: 'grid', placeItems: 'center', height: '100vh', px: 2 }}>
        <Alert severity="warning" sx={{ maxWidth: 480 }}
          action={<Button color="inherit" onClick={() => void refresh()}>Retry</Button>}>
          Can&apos;t reach the server. You are still signed in; retry in a moment.
        </Alert>
      </Box>
    );
  if (!user) return <Navigate to="/login" state={{ from: location }} replace />;
  if (mustChangePassword && location.pathname !== '/change-password') return <Navigate to="/change-password" replace />;
  if (permission && !can(permission)) return <NotAuthorised />;
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/activate" element={<ResetPasswordPage mode="activate" />} />
      <Route path="/request-access" element={<RequestAccessPage />} />
      <Route
        path="/change-password"
        element={
          <Protected>
            <ChangePasswordPage />
          </Protected>
        }
      />
      <Route
        element={
          <Protected>
            <Layout />
          </Protected>
        }
      >
        <Route index element={<Protected permission="dashboard:view"><DashboardPage /></Protected>} />
        <Route path="loans" element={<Protected permission="loan:read"><LoansPage /></Protected>} />
        <Route path="loans/new" element={<Protected permission="loan:write"><LoanFormPage /></Protected>} />
        <Route path="loans/:id" element={<Protected permission="loan:read"><LoanDetailPage /></Protected>} />
        <Route path="loans/:id/edit" element={<Protected permission="loan:write"><LoanFormPage /></Protected>} />
        <Route path="uploads" element={<Protected permission="loan:upload"><BulkUploadPage /></Protected>} />
        <Route path="simulate/bulk" element={<Protected permission="simulation:bulk"><BulkSimulatorPage /></Protected>} />
        <Route path="simulate/:loanId" element={<Protected permission="simulation:create"><SimulatorPage /></Protected>} />
        <Route path="bulk-simulations" element={<Protected permission="simulation:bulk"><BulkSimulationsPage /></Protected>} />
        <Route path="bulk-simulations/:id" element={<Protected permission="simulation:bulk"><BulkSimulationDetailPage /></Protected>} />
        <Route path="simulations" element={<Protected permission="simulation:read"><SimulationsPage /></Protected>} />
        <Route path="simulations/:id" element={<Protected permission="simulation:read"><SimulationDetailPage /></Protected>} />
        <Route path="schemes" element={<Protected permission="scheme:manage"><SchemesPage /></Protected>} />
        <Route path="users" element={<Protected permission="user:manage"><UsersPage /></Protected>} />
        <Route path="reports" element={<Protected permission="report:view"><ReportsPage /></Protected>} />
        <Route path="repayment-schedules" element={<Protected permission="simulation:read"><RepaymentSchedulesPage /></Protected>} />
        <Route path="settings" element={<Protected permission="user:manage"><SettingsPage /></Protected>} />
        <Route path="audit" element={<Protected permission="audit:view"><AuditPage /></Protected>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
