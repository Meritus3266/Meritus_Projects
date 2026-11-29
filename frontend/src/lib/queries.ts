import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, ApiError } from './api';
import type { Category, UserOut } from './types';

export function useCategories() {
  return useQuery<Category[], ApiError>({
    queryKey: ['categories'],
    queryFn: api.categories,
    staleTime: 5 * 60_000,
  });
}

// Supervisors only. Agents never call the user list.
export function useUsers(enabled = true) {
  return useQuery<UserOut[], ApiError>({
    queryKey: ['users'],
    queryFn: () => api.listUsers(),
    enabled,
    staleTime: 60_000,
  });
}

export function useNames<T extends { id: string }>(items: T[] | undefined, pick: (item: T) => string) {
  return useMemo(() => new Map((items ?? []).map((item) => [item.id, pick(item)])), [items, pick]);
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}
