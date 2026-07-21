import { useCallback, useEffect, useState } from 'react';
import { fetchHealth, fetchMemory, fetchRelated, getToken, setToken, setUnauthorizedHandler } from './api';
import type { Health, MemoryDetail, RelatedMemory } from './api';
import { ToastProvider, icons, LAYER_COLORS, Chip, ScoreBar, Spinner, FeedbackButtons, layerColor } from './components/common';
import Explorer from './components/Explorer';
import type { LayerCommand } from './components/Explorer';
import { HealthPage, MetricsPage, MaintenancePage } from './components/System';
import { GraphPage, TimelinePage } from './components/Views';

type Page = 'memories' | 'graph' | 'timeline' | 'maintenance' | 'metrics' | 'health';

const NAV: { key: Page; label: string; icon: keyof typeof icons }[] = [
  { key: 'memories', label: 'Memories', icon: 'search' },
  { key: 'graph', label: 'Graph', icon: 'graph' },
  { key: 'timeline', label: 'Timeline', icon: 'clock' },
  { key: 'maintenance', label: 'Maintenance', icon: 'wrench' },
  { key: 'metrics', label: 'Metrics', icon: 'pulse' },
  { key: 'health', label: 'Health', icon: 'heart' },
];

const RAIL: { n: number; name: string; sub: string }[] = [
  { n: 1, name: 'Hot cache', sub: 'volatile' },
  { n: 2, name: 'Semantic', sub: 'facts' },
  { n: 3, name: 'Procedural', sub: 'how-to' },
  { n: 4, name: 'Episodic', sub: 'events' },
  { n: 5, name: 'Reflections', sub: 'distilled' },
];

export default function App() {
  const [page, setPage] = useState<Page>('memories');
  const [health, setHealth] = useState<Health | null>(null);
  const [reachable, setReachable] = useState(true);
  const [fontScale, setFontScale] = useState(() => localStorage.getItem('engram-font') || 'medium');
  const [layerCmd, setLayerCmd] = useState<LayerCommand | null>(null);
  const [tokenOpen, setTokenOpen] = useState(false);
  const [modalMemory, setModalMemory] = useState<string | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute('data-font', fontScale);
    localStorage.setItem('engram-font', fontScale);
  }, [fontScale]);

  useEffect(() => { setUnauthorizedHandler(() => setTokenOpen(true)); }, []);

  const refreshHealth = useCallback(() => {
    fetchHealth()
      .then(h => { setHealth(h); setReachable(true); })
      .catch(() => setReachable(false));
  }, []);
  useEffect(() => { refreshHealth(); const i = setInterval(refreshHealth, 12_000); return () => clearInterval(i); }, [refreshHealth]);

  const focusLayer = (n: number) => {
    setPage('memories');
    setLayerCmd(c => ({ n, ts: (c?.ts ?? 0) + 1 }));
  };

  const status = !reachable ? 'down' : health?.status === 'ok' ? 'ok' : 'degraded';

  return (
    <ToastProvider>
      <div className="shell">
        <aside className="sidebar">
          <div>
            <div className="brand">
              <div className="brand-mark">En</div>
              <div>
                <div className="brand-name">Engram</div>
                <div className="brand-sub">
                  <span className={`pulse ${status === 'ok' ? '' : status}`} />
                  {status === 'down' ? 'offline' : `${health?.total_memories ?? '—'} memories`}
                </div>
              </div>
            </div>
          </div>

          <div className="rail">
            <div className="rail-title">Layers · hot → deep</div>
            {RAIL.map(r => {
              const count = health?.layers?.[String(r.n)]?.count ?? 0;
              const active = page === 'memories' && layerCmd?.n === r.n;
              return (
                <button
                  key={r.n}
                  className={`rail-row ${active ? 'active' : ''}`}
                  style={{ '--rail-color': LAYER_COLORS[String(r.n)] } as React.CSSProperties}
                  onClick={() => focusLayer(r.n)}
                  title={`Browse layer ${r.n}`}
                >
                  <span className="rail-bar" />
                  <span className="rail-name"><b>L{r.n} {r.name}</b><span>{r.sub}</span></span>
                  <span className="rail-count">{count}</span>
                </button>
              );
            })}
          </div>

          <nav className="nav" aria-label="Pages">
            {NAV.map(n => (
              <button key={n.key} className={`nav-item ${page === n.key ? 'active' : ''}`} onClick={() => setPage(n.key)}>
                {icons[n.icon]} {n.label}
              </button>
            ))}
          </nav>

          <div className="sidebar-foot">
            <button className="nav-item" onClick={() => setTokenOpen(true)}>
              {icons.key} API token{getToken() ? ' ·' : ''}
            </button>
            <div className="font-controls" role="group" aria-label="Text size">
              {(['small', 'medium', 'large'] as const).map(s => (
                <button key={s} className={fontScale === s ? 'active' : ''} onClick={() => setFontScale(s)}>
                  {s[0].toUpperCase()}
                </button>
              ))}
            </div>
          </div>
        </aside>

        <main className="main">
          <div className="main-inner">
            {!reachable && (
              <div className="banner danger">
                <b>Engram is unreachable.</b>&nbsp;Check that the server is running and this page is served from it.
              </div>
            )}
            {page === 'memories' && <Explorer layerCmd={layerCmd} />}
            {page === 'graph' && <GraphPage openMemory={setModalMemory} />}
            {page === 'timeline' && <TimelinePage openMemory={setModalMemory} />}
            {page === 'maintenance' && <MaintenancePage />}
            {page === 'metrics' && <MetricsPage />}
            {page === 'health' && <HealthPage />}
          </div>
        </main>
      </div>

      {tokenOpen && <TokenDialog onClose={() => setTokenOpen(false)} />}
      {modalMemory && (
        // Reuse Explorer's modal by rendering Explorer's detail through a lightweight wrapper:
        <MemoryQuickView key={modalMemory} id={modalMemory} onClose={() => setModalMemory(null)} onOpenOther={setModalMemory} />
      )}
    </ToastProvider>
  );
}

function TokenDialog({ onClose }: { onClose: () => void }) {
  const [value, setValue] = useState(getToken());
  const save = () => { setToken(value.trim()); onClose(); };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" onClick={e => e.stopPropagation()} role="dialog" aria-label="API token">
        <h3>API token</h3>
        <p style={{ color: 'var(--muted)', fontSize: '0.92em', marginBottom: 10 }}>
          Required when the server sets <code style={{ fontFamily: 'var(--mono)' }}>ENGRAM_AUTH_TOKEN</code>.
          Stored only in this browser.
        </p>
        <input
          type="password"
          placeholder="Bearer token"
          value={value}
          onChange={e => setValue(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') save(); }}
          autoFocus
        />
        <div className="dialog-actions">
          {value && <button className="btn danger" onClick={() => { setToken(''); setValue(''); }}>Clear</button>}
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" onClick={save}>Save token</button>
        </div>
      </div>
    </div>
  );
}

// Small standalone detail view for graph/timeline clicks (Explorer has its own richer modal inline).
function MemoryQuickView({ id, onClose, onOpenOther }: { id: string; onClose: () => void; onOpenOther: (id: string) => void }) {
  const [detail, setDetail] = useState<MemoryDetail | null>(null);
  const [related, setRelated] = useState<RelatedMemory[]>([]);
  const [err, setErr] = useState('');
  useEffect(() => {
    fetchMemory(id).then(setDetail).catch(e => setErr((e as Error).message));
    fetchRelated(id).then(r => setRelated(r.related || [])).catch(() => {});
  }, [id]);
  const color = detail ? layerColor('', detail.category) : 'var(--teal)';
  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" onClick={e => e.stopPropagation()} role="dialog" aria-label="Memory">
        {err && <div className="banner danger">{err}</div>}
        {!detail && !err && <Spinner />}
        {detail && (
          <>
            <div className="mem-top" style={{ marginBottom: 10 }}>
              <Chip color={color}>{detail.category}</Chip>
              <span className="score">imp {detail.importance.toFixed(2)} · recalled {detail.access_count}×</span>
            </div>
            <div className="mem-content" style={{ fontSize: '1.03em' }}>{detail.content}</div>
            {related.length > 0 && (
              <>
                <h3 style={{ marginTop: 14 }}>Related</h3>
                <div className="mem-list">
                  {related.slice(0, 4).map(r => (
                    <button key={r.id} className="mem-card" style={{ textAlign: 'left', cursor: 'pointer', '--mem-color': layerColor('', r.category) } as React.CSSProperties} onClick={() => onOpenOther(r.id)}>
                      <div className="mem-top"><Chip color={layerColor('', r.category)}>{r.category.replace(/^L[345]_/, '')}</Chip><ScoreBar score={r.score} /></div>
                      <div className="mem-content" style={{ fontSize: '0.94em' }}>{r.content.slice(0, 160)}{r.content.length > 160 ? '…' : ''}</div>
                    </button>
                  ))}
                </div>
              </>
            )}
            <div className="dialog-actions">
              <FeedbackButtons memoryId={detail.id} />
              <button className="btn sm" onClick={onClose}>Close</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
