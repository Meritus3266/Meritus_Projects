import { createClient } from '@supabase/supabase-js';
import { config } from './config';

// Used for sign in and the session only. All data goes through the FastAPI backend.
export const supabase = createClient(
  config.supabaseUrl || 'http://missing.invalid',
  config.supabaseAnonKey || 'missing',
  { auth: { persistSession: true, autoRefreshToken: true } },
);
