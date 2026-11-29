import { NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '../auth/AuthProvider';

const AGENT_NAV = [
  { to: '/new', label: 'New report' },
  { to: '/reports', label: 'My reports' },
];

const SUPERVISOR_NAV = [
  { to: '/overview', label: 'Overview' },
  { to: '/reports', label: 'Reports' },
  { to: '/queue', label: 'Review' },
  { to: '/assistant', label: 'Assistant' },
  { to: '/users', label: 'Users' },
  { to: '/audit', label: 'Audit log' },
];

export function Layout() {
  const { profile, signOut } = useAuth();
  const nav = profile?.role === 'supervisor' ? SUPERVISOR_NAV : AGENT_NAV;

  return (
    <div className="app">
      <aside className="sidebar">
        <nav className="nav" aria-label="Main">
          {nav.map((item) => (
            <NavLink key={item.to} to={item.to}>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="account">
          <span className="account-name">{profile?.full_name}</span>
          <NavLink to="/account/password">Password</NavLink>
          <button onClick={() => void signOut()}>Sign out</button>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
