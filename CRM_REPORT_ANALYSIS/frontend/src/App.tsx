import { Navigate, Route, Routes } from 'react-router-dom';
import { useAuth } from './auth/AuthProvider';
import { Gate, SupervisorOnly } from './auth/Guards';
import { LoginPage } from './pages/LoginPage';
import { ChangePasswordPage } from './pages/ChangePasswordPage';
import { NewReportPage } from './pages/NewReportPage';
import { ReportsPage } from './pages/ReportsPage';
import { ReportDetailPage } from './pages/ReportDetailPage';
import { OverviewPage } from './pages/OverviewPage';
import { QueuePage } from './pages/QueuePage';
import { UsersPage } from './pages/UsersPage';
import { AuditPage } from './pages/AuditPage';
import { AssistantPage } from './pages/AssistantPage';

function Home() {
  const { profile } = useAuth();
  // Agents land on the form they use all day. Supervisors land on the overview.
  return <Navigate to={profile?.role === 'supervisor' ? '/overview' : '/new'} replace />;
}

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Gate />}>
        <Route index element={<Home />} />
        <Route path="new" element={<NewReportPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="reports/:id" element={<ReportDetailPage />} />
        <Route path="account/password" element={<ChangePasswordPage />} />
        <Route element={<SupervisorOnly />}>
          <Route path="overview" element={<OverviewPage />} />
          <Route path="queue" element={<QueuePage />} />
          <Route path="assistant" element={<AssistantPage />} />
          <Route path="users" element={<UsersPage />} />
          <Route path="audit" element={<AuditPage />} />
        </Route>
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
