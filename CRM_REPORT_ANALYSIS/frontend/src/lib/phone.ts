// Same rule as the backend: digits, spaces and hyphens, exactly 11 digits.
export const PHONE_MESSAGE = 'Enter 11 digits. Spaces and hyphens are allowed.';

export function phoneDigits(raw: string): string {
  return raw.replace(/[ -]/g, '');
}

export function phoneError(raw: string): string | null {
  const text = raw.trim();
  if (!text || !/^[0-9 -]+$/.test(text) || phoneDigits(text).length !== 11) return PHONE_MESSAGE;
  return null;
}
