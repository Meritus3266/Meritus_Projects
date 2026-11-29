import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import { api, ApiError } from '../lib/api';
import { phoneDigits, phoneError } from '../lib/phone';
import { useCategories } from '../lib/queries';
import type { ReportCreated } from '../lib/types';
import { Field, Notice, PageHead } from '../components/ui';

type Errors = { category?: string; phone?: string; description?: string };

// 08055550001 becomes 0805 555 0001.
function groupPhone(raw: string): string {
  const digits = phoneDigits(raw.trim());
  if (!/^[0-9]{11}$/.test(digits)) return raw;
  return `${digits.slice(0, 4)} ${digits.slice(4, 7)} ${digits.slice(7)}`;
}

export function NewReportPage() {
  const categories = useCategories();
  const [categoryId, setCategoryId] = useState('');
  const [phone, setPhone] = useState('');
  const [description, setDescription] = useState('');
  const [errors, setErrors] = useState<Errors>({});
  const [saved, setSaved] = useState<ReportCreated | null>(null);
  const first = useRef<HTMLSelectElement>(null);

  // One key per distinct report: sending it again after a dropped connection returns the
  // original instead of a copy. Changing any field makes a new key.
  const attempt = useRef<{ signature: string; key: string } | null>(null);
  function keyFor(signature: string): string {
    if (attempt.current?.signature !== signature) attempt.current = { signature, key: crypto.randomUUID() };
    return attempt.current.key;
  }

  const create = useMutation<ReportCreated, ApiError, void>({
    mutationFn: () => {
      const body = { category_id: categoryId, customer_phone: phone.trim(), original_description: description };
      return api.createReport(body, keyFor(JSON.stringify(body)));
    },
    onSuccess: (result) => {
      setSaved(result);
      attempt.current = null;
      setCategoryId('');
      setPhone('');
      setDescription('');
      first.current?.focus();
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    setSaved(null);
    const next: Errors = {};
    if (!categoryId) next.category = 'Choose a category.';
    if (phoneError(phone)) next.phone = 'Enter 11 digits.';
    if (!description.trim()) next.description = 'Enter the description.';
    setErrors(next);
    if (Object.keys(next).length === 0) create.mutate();
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) event.currentTarget.form?.requestSubmit();
  }

  return (
    <>
      <PageHead title="New report" />
      {create.error && <Notice kind="error">{create.error.message}</Notice>}
      {categories.error && <Notice kind="error">{categories.error.message}</Notice>}

      <form className="form" onSubmit={submit} noValidate>
        <Field label="Category" htmlFor="category" error={errors.category}>
          <select id="category" ref={first} value={categoryId} onChange={(e) => setCategoryId(e.target.value)} autoFocus>
            <option value="" />
            {categories.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Phone" htmlFor="phone" error={errors.phone}>
          <input
            id="phone"
            type="tel"
            inputMode="tel"
            autoComplete="off"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            onBlur={() => setPhone(groupPhone(phone))}
          />
        </Field>
        <Field label="Description" htmlFor="description" error={errors.description}>
          <textarea id="description" rows={8} maxLength={5000} value={description} onChange={(e) => setDescription(e.target.value)} onKeyDown={onKey} />
        </Field>
        <div className="form-actions">
          <button className="btn btn-primary" disabled={create.isPending} title="Save (Ctrl or Cmd + Enter)">
            {create.isPending ? 'Saving' : 'Save'}
          </button>
          {saved && (
            <span className="saved" role="status">
              {saved.duplicate ? 'Already saved.' : 'Saved.'} <Link to={`/reports/${saved.id}`}>View</Link>
            </span>
          )}
        </div>
      </form>
    </>
  );
}
