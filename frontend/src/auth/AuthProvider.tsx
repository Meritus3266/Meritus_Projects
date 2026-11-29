import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { Session } from '@supabase/supabase-js';
import { supabase } from '../lib/supabase';
import { api, ApiError, PROFILE_STALE_EVENT } from '../lib/api';
import type { Profile } from '../lib/types';

interface AuthValue {
  loading: boolean;
  session: Session | null;
  profile: Profile | null;
  profileError: string | null;
  notice: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  refreshProfile: () => Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

function signInMessage(error: { message: string; code?: string }): string {
  switch (error.code) {
    case 'invalid_credentials':
      return 'The email or password is not correct.';
    case 'email_not_confirmed':
      return 'This email is not confirmed yet. Ask a supervisor to confirm the account.';
    case 'user_banned':
      return 'This account has been disabled. Ask a supervisor for help.';
    case 'over_request_rate_limit':
      return 'Too many attempts. Wait a minute and try again.';
  }
  const text = error.message.toLowerCase();
  if (text.includes('api key')) return 'The app is set up with the wrong Supabase key. Check frontend/.env.';
  if (text.includes('fetch') || text.includes('network')) {
    return 'Cannot reach the sign in service. Check your connection and the Supabase URL.';
  }
  return error.message;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  // undefined means "still checking for a saved session".
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    void supabase.auth.getSession().then(({ data }) => setSession(data.session));
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next));
    return () => data.subscription.unsubscribe();
  }, []);

  const userId = session?.user.id;
  const profileQuery = useQuery<Profile, ApiError>({
    queryKey: ['me', userId],
    queryFn: api.me,
    enabled: Boolean(userId),
    retry: false,
  });

  // A disabled account or an expired token ends the session with a clear message.
  const error = profileQuery.error;
  useEffect(() => {
    if (!error) return;
    if (error.status === 403) {
      setNotice('This account is not active. Ask a supervisor for help.');
      void supabase.auth.signOut();
    } else if (error.status === 401) {
      setNotice('Your session ended. Sign in again.');
    }
  }, [error]);

  // Clear every cached answer when someone signs out, so the next person never sees them.
  useEffect(() => {
    if (session === null) queryClient.clear();
  }, [session, queryClient]);

  const { refetch } = profileQuery;
  const refreshProfile = useCallback(async () => {
    await refetch();
  }, [refetch]);

  // The API tells us when a supervisor reset this user's password during their session.
  useEffect(() => {
    const handler = () => void refetch();
    window.addEventListener(PROFILE_STALE_EVENT, handler);
    return () => window.removeEventListener(PROFILE_STALE_EVENT, handler);
  }, [refetch]);

  const signIn = useCallback(async (email: string, password: string) => {
    setNotice(null);
    const { error: signInError } = await supabase.auth.signInWithPassword({
      email: email.trim(),
      password,
    });
    if (signInError) throw new Error(signInMessage(signInError));
  }, []);

  const signOut = useCallback(async () => {
    await supabase.auth.signOut();
  }, []);

  const value = useMemo<AuthValue>(() => {
    const status = error?.status;
    const unrecoverable = status === 401 || status === 403;
    return {
      loading: session === undefined || (Boolean(session) && profileQuery.isPending),
      session: session ?? null,
      profile: profileQuery.data ?? null,
      profileError: error && !unrecoverable ? error.message : null,
      notice,
      signIn,
      signOut,
      refreshProfile,
    };
  }, [session, profileQuery.isPending, profileQuery.data, error, notice, signIn, signOut, refreshProfile]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
