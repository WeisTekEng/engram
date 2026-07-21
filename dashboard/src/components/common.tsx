/* eslint-disable react-refresh/only-export-components -- shared UI primitives module; HMR granularity tradeoff is intentional */
import { createContext, useCallback, useContext, useState } from 'react';
import type { ReactNode } from 'react';
import { sendFeedback } from '../api';
export { LAYER_COLORS, layerColor, importanceColor, timeAgo } from './format';

// ── Toasts ─────────────────────────────────────────────────────────

interface Toast { id: number; text: string; error?: boolean }
const ToastCtx = createContext<(text: string, error?: boolean) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((text: string, error = false) => {
    const id = Date.now() + Math.random();
    setToasts(t => [...t, { id, text, error }]);
    setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 3800);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map(t => (
          <div key={t.id} className={`toast ${t.error ? 'error' : ''}`}>{t.text}</div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

// ── Small pieces ───────────────────────────────────────────────────

export function Chip({ color, children, className = '' }: { color?: string; children: ReactNode; className?: string }) {
  return (
    <span className={`chip ${className}`} style={color ? ({ '--chip-color': color } as React.CSSProperties) : undefined}>
      {children}
    </span>
  );
}

export function ScoreBar({ score, color }: { score: number; color?: string }) {
  const pct = Math.max(0, Math.min(1, score)) * 100;
  return (
    <span className="score" title={`similarity ${score.toFixed(3)}`}>
      <span className="score-bar" style={color ? ({ '--mem-color': color } as React.CSSProperties) : undefined}>
        <span className="score-fill" style={{ width: `${pct}%` }} />
      </span>
      {score.toFixed(2)}
    </span>
  );
}

export function Spinner() { return <div className="spinner" aria-label="Loading" />; }

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><b>{title}</b>{children}</div>;
}

// Minimal inline icons (stroke inherits currentColor)
const I = (d: string) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={d} /></svg>
);
export const icons = {
  search: I('M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3'),
  graph: I('M5 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm14 7a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm0-10a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM7 10l10-3M7 11l10 6'),
  clock: I('M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 3'),
  wrench: I('M14.7 6.3a4.5 4.5 0 0 0-6 6L3 18l3 3 5.7-5.7a4.5 4.5 0 0 0 6-6L14 13l-3-3 3.7-3.7z'),
  pulse: I('M3 12h4l2-7 4 14 2-7h6'),
  heart: I('M12 21C7 16.6 3 13.2 3 9a5 5 0 0 1 9-3 5 5 0 0 1 9 3c0 4.2-4 7.6-9 12z'),
  up: I('M7 10l5-5 5 5M7 20l5-5 5 5'),
  thumbUp: I('M7 10v11H4a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1h3zm0 0l4-7a2.4 2.4 0 0 1 2.5 2.4L13 9h6a2 2 0 0 1 2 2.4l-1.4 7A2 2 0 0 1 17.6 20H7'),
  thumbDown: I('M17 14V3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-3zm0 0l-4 7a2.4 2.4 0 0 1-2.5-2.4L11 15H5a2 2 0 0 1-2-2.4l1.4-7A2 2 0 0 1 6.4 4H17'),
  swap: I('M4 7h13l-3-3m6 13H7l3 3'),
  open: I('M14 3h7v7m0-7L10 14M10 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5'),
  key: I('M21 2l-2 2m-6.6 6.6a5 5 0 1 1-7 7 5 5 0 0 1 7-7zm0 0L19 4m-3 3l2 2'),
};

// ── Feedback buttons (shared by cards + modal) ─────────────────────

export function FeedbackButtons({ memoryId, onArchived }: { memoryId: string; onArchived?: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const vote = async (helpful: boolean) => {
    if (busy) return;
    setBusy(true);
    try {
      const r = await sendFeedback(memoryId, helpful);
      if (r.archived) {
        toast('Memory archived after repeated unhelpful votes');
        onArchived?.();
      } else {
        toast(helpful ? `Marked helpful — importance ${r.importance.toFixed(2)}` : `Marked unhelpful — importance ${r.importance.toFixed(2)}`);
      }
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <button className="icon-btn up" title="This memory helped" onClick={() => vote(true)} disabled={busy}>{icons.thumbUp}</button>
      <button className="icon-btn down" title="This memory was wrong or unhelpful" onClick={() => vote(false)} disabled={busy}>{icons.thumbDown}</button>
    </>
  );
}
