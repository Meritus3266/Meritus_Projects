import { Navigate, Outlet } from 'react-router-dom';
import { useAuth } from './AuthProvider';
import { Layout } from '../components/Layout';
import { Splash } from '../components/Splash';
import { ChangePasswordPage } from '../pages/ChangePasswordPage';

// Everything behind sign in. A user with a temporary password sees only the change screen.
export function Gate() {
  const { loading, session, profile, profileError, refreshProfile, signOut } = useAuth();

  if (loading) return <Splash />;
  if (!session) return <Navigate to="/login" replace />;
  if (profileError) {
    return (
      <Splash>
        <p className="splash-text">{profileError}</p>
        <div className="row-actions">
          <button className="btn btn-primary" onClick={() => void refreshProfile()}>
            Try again
          </button>
          <button className="btn btn-quiet" onClick={() => void signOut()}>
            Sign out
          </button>
        </div>
      </Splash>
    );
  }
  if (!profile) return <Splash />;
  if (profile.must_change_password) return <ChangePasswordPage forced />;
  return <Layout />;
}

export function SupervisorOnly() {
  const { profile } = useAuth();
  if (profile?.role !== 'supervisor') return <Navigate to="/" replace />;
  return <Outlet />;
}
