const env = import.meta.env;

export const config = {
  supabaseUrl: (env.VITE_SUPABASE_URL ?? '').trim(),
  supabaseAnonKey: (env.VITE_SUPABASE_ANON_KEY ?? '').trim(),
  apiUrl: (env.VITE_API_URL ?? 'http://127.0.0.1:8000').trim().replace(/\/$/, ''),
};

export const missingConfig: string[] = [
  !config.supabaseUrl && 'VITE_SUPABASE_URL',
  !config.supabaseAnonKey && 'VITE_SUPABASE_ANON_KEY',
].filter(Boolean) as string[];

// The organisation works in Lagos time. The backend already groups days this way.
export const TIMEZONE = 'Africa/Lagos';

export const PAGE_SIZE = 20;
