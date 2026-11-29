import { TIMEZONE } from './config';

const ymd = new Intl.DateTimeFormat('en-CA', {
  timeZone: TIMEZONE,
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

const longDay = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
});

const shortDay = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short' });

// Today's date in Lagos as YYYY-MM-DD.
export function todayLagos(): string {
  return ymd.format(new Date());
}

export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

// 2026-11-03 becomes 3 Nov 2026.
export function formatDate(iso: string): string {
  return longDay.format(new Date(`${iso.slice(0, 10)}T12:00:00Z`));
}

export function shortLabel(iso: string): string {
  return shortDay.format(new Date(`${iso.slice(0, 10)}T12:00:00Z`));
}

// A bucket start can be a plain date or a full timestamp. Either way, return its Lagos date.
export function dayKey(value: string): string {
  return value.length === 10 ? value : ymd.format(new Date(value));
}

export function eachDay(from: string, to: string): string[] {
  const days: string[] = [];
  for (let d = from; d <= to && days.length < 400; d = addDays(d, 1)) days.push(d);
  return days;
}
