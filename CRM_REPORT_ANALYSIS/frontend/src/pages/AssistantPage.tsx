import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { api, ApiError } from '../lib/api';
import { formatDate } from '../lib/dates';
import type { AssistantResponse } from '../lib/types';
import { Notice, PageHead } from '../components/ui';

interface Message {
  id: number;
  role: 'user' | 'assistant';
  text: string;
  meta?: AssistantResponse;
}

const EXAMPLES = [
  'How many negative reports did we get this week?',
  'Compare this month with last month',
  'Which agent had the most reports last week?',
  'Show the trend for the last 14 days',
];

const INTENT_LABEL: Record<string, string> = {
  overview: 'Summary',
  breakdown_by_category: 'Reports by category',
  breakdown_by_agent: 'Reports by agent',
  timeseries: 'Trend over time',
  queue: 'Review queue',
  list_messages: 'List of reports',
};

function understood(meta: AssistantResponse): string | null {
  const i = meta.interpretation;
  if (!i || meta.status !== 'answered') return null;
  const what = INTENT_LABEL[i.intent] ?? i.intent;
  const range =
    i.start_date && i.end_date
      ? i.start_date === i.end_date
        ? formatDate(i.start_date)
        : `${formatDate(i.start_date)} to ${formatDate(i.end_date)}`
      : null;
  const compared = i.compared_with ? `, vs ${i.compared_with}` : '';
  return `${what}${range ? `, ${range}` : ''}${compared}`;
}

export function AssistantPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState('');
  const [error, setError] = useState<string | null>(null);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);

  const ask = useMutation<AssistantResponse, ApiError, string>({
    mutationFn: (text) =>
      api.askAssistant(
        text,
        // The server keeps the last six turns of context, each up to 500 characters.
        messages.slice(-6).map((m) => ({ role: m.role, text: m.text.slice(0, 500) })),
      ),
    onSuccess: (result) => {
      setError(null);
      setMessages((current) => [
        ...current,
        { id: nextId.current++, role: 'assistant', text: result.answer, meta: result },
      ]);
    },
    onError: (err) => {
      const wait = err.retryAfter ? ` Try again in ${err.retryAfter} seconds.` : '';
      setError(`${err.message}${wait}`);
    },
  });

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' });
  }, [messages, ask.isPending]);

  function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || ask.isPending) return;
    setError(null);
    ask.mutate(trimmed);
    setMessages((current) => [...current, { id: nextId.current++, role: 'user', text: trimmed }]);
    setQuestion('');
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    send(question);
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      send(question);
    }
  }

  return (
    <>
      <PageHead title="Assistant" />

      <section className="chat" aria-live="polite">
        {messages.length === 0 && (
          <div className="chat-empty">
            <div className="chips">
              {EXAMPLES.map((example) => (
                <button key={example} type="button" className="chip" onClick={() => send(example)}>
                  {example}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`bubble bubble-${m.role}`}>
            <p>{m.text}</p>
            {m.meta && understood(m.meta) && <p className="bubble-meta">{understood(m.meta)}</p>}
          </div>
        ))}
        {ask.isPending && <div className="bubble bubble-assistant muted">Working it out</div>}
        <div ref={endRef} />
      </section>

      {error && <Notice kind="error">{error}</Notice>}

      <form className="chat-form" onSubmit={submit}>
        <label htmlFor="question" className="visually-hidden">
          Your question
        </label>
        <textarea
          id="question"
          rows={2}
          maxLength={500}
          value={question}
          placeholder="Ask about the reports"
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={onKey}
        />
        <button className="btn btn-primary" disabled={ask.isPending || !question.trim()}>
          Ask
        </button>
      </form>
    </>
  );
}
