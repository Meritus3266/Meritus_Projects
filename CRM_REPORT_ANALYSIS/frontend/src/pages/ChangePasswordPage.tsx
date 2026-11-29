import { useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useAuth } from '../auth/AuthProvider';
import { api, ApiError } from '../lib/api';
import { Field, Notice, PageHead } from '../components/ui';

const MIN = 10;
const MAX = 72;

// forced: a temporary password is in use, so nothing else is available until this is done.
export function ChangePasswordPage({ forced = false }: { forced?: boolean }) {
  const { refreshProfile, signOut } = useAuth();
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [problem, setProblem] = useState<string | null>(null);

  const change = useMutation<void, ApiError, string>({
    mutationFn: (value) => api.changePassword(value),
    onSuccess: async () => {
      setPassword('');
      setConfirm('');
      await refreshProfile();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    if (password.length < MIN) return setProblem(`Use at least ${MIN} characters.`);
    if (password.length > MAX) return setProblem(`Use no more than ${MAX} characters.`);
    if (!password.trim()) return setProblem('The password cannot be blank.');
    if (password !== confirm) return setProblem('The passwords do not match.');
    setProblem(null);
    change.mutate(password);
  }

  const form = (
    <form className={forced ? 'auth-panel' : 'form'} onSubmit={submit} noValidate>
      {forced && <h1>Choose a new password</h1>}
      {(problem ?? change.error?.message) && <Notice kind="error">{problem ?? change.error?.message}</Notice>}
      {change.isSuccess && !forced && <Notice kind="success">Password changed.</Notice>}
      <Field label="New password" htmlFor="new-password">
        <input id="new-password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus />
      </Field>
      <Field label="Confirm password" htmlFor="confirm-password">
        <input id="confirm-password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </Field>
      <button className={`btn btn-primary${forced ? ' btn-wide' : ''}`} disabled={change.isPending}>
        {change.isPending ? 'Saving' : 'Save'}
      </button>
    </form>
  );

  if (!forced) {
    return (
      <>
        <PageHead title="Password" />
        {form}
      </>
    );
  }

  return (
    <div className="auth-screen">
      <div>
        {form}
        <p className="auth-foot">
          <button className="link-button" onClick={() => void signOut()}>
            Sign out
          </button>
        </p>
      </div>
    </div>
  );
}
