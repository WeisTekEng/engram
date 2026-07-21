import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  recall, fetchTimeline, fetchMemory, fetchRelated, supersede, forget, remember,
} from '../api';
import type { UnifiedHit, TimelineEntry, MemoryDetail, RelatedMemory } from '../api';
import {
  Chip, ScoreBar, Spinner, Empty, FeedbackButtons, useToast,
  layerColor, importanceColor, timeAgo, icons,
} from './common';

const LAYER_FILTERS: { n: number; label: string; color: string }[] = [
  { n: 2, label: 'L2 semantic', color: 'var(--l2)' },
  { n: 3, label: 'L3 procedural', color: 'var(--l3)' },
  { n: 4, label: 'L4 episodic', color: 'var(--l4)' },
  { n: 5, label: 'L5 reflections', color: 'var(--l5)' },
];

const TIME_RANGES: { key: string; label: string; hours?: number }[] = [
  { key: 'all', label: 'any time' },
  { key: '24h', label: 'last 24h', hours: 24 },
  { key: '7d', label: 'last 7 days', hours: 24 * 7 },
  { key: '30d', label: 'last 30 days', hours: 24 * 30 },
];

interface CardItem {
  id: string; content: string; category: string; layerLabel: string;
  importance: number; score?: number; keyword?: boolean; archived?: boolean;
  created_at?: string; scope?: string;
}

export interface LayerCommand { n: number; ts: number }

export default function Explorer({ layerCmd }: { layerCmd: LayerCommand | null }) {
  const toast = useToast();
  const [query, setQuery] = useState('');
  const [layers, setLayers] = useState<number[]>([]);
  const [scope, setScope] = useState('');
  const [range, setRange] = useState('all');
  const [showArchived, setShowArchived] = useState(false);
  const [loading, setLoading] = useState(false);
  const [hits, setHits] = useState<CardItem[] | null>(null); // null = browse mode
  const [recent, setRecent] = useState<TimelineEntry[]>([]);
  const [detailId, setDetailId] = useState<string | null>(null);
  const [supersedeTarget, setSupersedeTarget] = useState<CardItem | null>(null);
  const [showAdd, setShowAdd] = useState(false);

  // Sidebar layer-rail clicks arrive as commands; apply them during
  // render (the sanctioned "adjust state when props change" pattern —
  // no effect, no cascading render).
  const [appliedCmd, setAppliedCmd] = useState(0);
  if (layerCmd && layerCmd.ts !== appliedCmd) {
    setAppliedCmd(layerCmd.ts);
    setLayers([layerCmd.n]);
    setHits(null);
  }

  // Recent memories: fetched on mount and whenever the nonce bumps
  // (after remember/supersede). setState happens in the promise
  // callback — the effect body itself only subscribes.
  const [recentNonce, setRecentNonce] = useState(0);
  const reloadRecent = () => setRecentNonce(n => n + 1);
  useEffect(() => {
    let alive = true;
    fetchTimeline()
      .then(t => { if (alive) setRecent(t.entries || []); })
      .catch(() => { /* surface stays empty */ });
    return () => { alive = false; };
  }, [recentNonce]);

  const doSearch = useCallback(async () => {
    const q = query.trim();
    if (!q) { setHits(null); return; }
    setLoading(true);
    try {
      const opts: Parameters<typeof recall>[1] = {
        limit: 25, min_score: 0.2, include_archived: showArchived,
      };
      if (layers.length) opts.layers = layers;
      if (scope.trim()) opts.scope = scope.trim();
      const tr = TIME_RANGES.find(r => r.key === range);
      if (tr?.hours) opts.since = new Date(Date.now() - tr.hours * 3600_000).toISOString();
      const res = await recall(q, opts);
      setHits((res.unified || []).map(hitToCard));
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setLoading(false);
    }
  }, [query, layers, scope, range, showArchived, toast]);

  const browseItems: CardItem[] = useMemo(() => {
    let items = recent.map(entryToCard);
    if (layers.length) {
      items = items.filter(i => {
        const ln = i.category.startsWith('L3_') ? 3 : i.category.startsWith('L4_') ? 4 : i.category.startsWith('L5_') ? 5 : 2;
        return layers.includes(ln);
      });
    }
    return items;
  }, [recent, layers]);

  const shown = hits ?? browseItems;
  const removeCard = (id: string) => {
    if (hits) setHits(h => (h || []).filter(x => x.id !== id));
    setRecent(r => r.filter(x => x.id !== id));
  };

  return (
    <>
      <div className="page-head">
        <div className="page-title">Memories</div>
        <div className="page-sub">
          {hits ? `${shown.length} results — vector + keyword fusion` : 'Most recent memories across all layers'}
        </div>
      </div>

      <div className="searchbar">
        <input
          type="text"
          placeholder="Search memories — natural language or exact identifiers (CS8618, gradlew…)"
          value={query}
          onChange={e => setQuery(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') doSearch(); }}
        />
        <button className="btn primary" onClick={doSearch}>{icons.search} Search</button>
        <button className="btn" onClick={() => setShowAdd(true)}>+ Remember</button>
      </div>

      <div className="filters">
        {LAYER_FILTERS.map(lf => (
          <button
            key={lf.n}
            className={`filter-chip ${layers.includes(lf.n) ? 'on' : ''}`}
            style={{ '--fc': lf.color } as React.CSSProperties}
            onClick={() => setLayers(ls => ls.includes(lf.n) ? ls.filter(x => x !== lf.n) : [...ls, lf.n])}
          >
            {lf.label}
          </button>
        ))}
        <span className="sep" />
        <input type="text" placeholder="scope (e.g. atlas)" value={scope} onChange={e => setScope(e.target.value)} />
        <select value={range} onChange={e => setRange(e.target.value)}>
          {TIME_RANGES.map(r => <option key={r.key} value={r.key}>{r.label}</option>)}
        </select>
        <label className="toggle">
          <input type="checkbox" checked={showArchived} onChange={e => setShowArchived(e.target.checked)} />
          archived
        </label>
        {(hits || layers.length > 0) && (
          <button className="filter-chip" onClick={() => { setQuery(''); setHits(null); setLayers([]); }}>clear</button>
        )}
      </div>

      {loading && <Spinner />}

      {!loading && shown.length === 0 && (
        <Empty title={hits ? 'No memories matched' : 'Nothing here yet'}>
          {hits
            ? 'Loosen the filters, widen the time range, or include archived memories.'
            : 'Store the first memory with “+ Remember”, or let your agents write through the MCP tools.'}
        </Empty>
      )}

      {!loading && shown.length > 0 && (
        <div className="mem-list">
          {shown.map(item => (
            <MemoryCard
              key={item.id}
              item={item}
              onOpen={() => setDetailId(item.id)}
              onSupersede={() => setSupersedeTarget(item)}
              onGone={() => removeCard(item.id)}
            />
          ))}
        </div>
      )}

      {detailId && (
        <MemoryModal
          key={detailId}
          id={detailId}
          onClose={() => setDetailId(null)}
          onOpenOther={id => setDetailId(id)}
          onGone={() => { removeCard(detailId); setDetailId(null); }}
        />
      )}
      {supersedeTarget && (
        <SupersedeDialog
          target={supersedeTarget}
          onClose={() => setSupersedeTarget(null)}
          onDone={() => { removeCard(supersedeTarget.id); setSupersedeTarget(null); reloadRecent(); }}
        />
      )}
      {showAdd && <RememberDialog onClose={() => setShowAdd(false)} onDone={() => { setShowAdd(false); reloadRecent(); }} />}
    </>
  );
}

function hitToCard(h: UnifiedHit): CardItem {
  return {
    id: h.memory_id,
    content: h.content,
    category: String((h.metadata?.category as string) || h.category),
    layerLabel: h.layer,
    importance: h.importance,
    score: h.score,
    keyword: h.keyword_match,
    archived: Boolean(h.metadata?.archived),
    created_at: (h.metadata?.created_at as string) || '',
    scope: (h.metadata?.scope as string) || '',
  };
}

function entryToCard(e: TimelineEntry): CardItem {
  return {
    id: e.id, content: e.content, category: e.category,
    layerLabel: e.category.startsWith('L3_') ? 'procedural'
      : e.category.startsWith('L4_') ? 'episodic'
      : e.category.startsWith('L5_') ? 'reflection' : 'memory',
    importance: e.importance, created_at: e.created_at,
  };
}

function MemoryCard({ item, onOpen, onSupersede, onGone }: {
  item: CardItem; onOpen: () => void; onSupersede: () => void; onGone: () => void;
}) {
  const color = layerColor(item.layerLabel, item.category);
  const displayCat = item.category.replace(/^L[345]_/, '');
  return (
    <article className={`mem-card ${item.archived ? 'archived' : ''}`} style={{ '--mem-color': color } as React.CSSProperties}>
      <div className="mem-top">
        <Chip color={color}>{displayCat}</Chip>
        {item.scope && <Chip className="outline">scope: {item.scope}</Chip>}
        {item.keyword && <Chip className="kw">keyword match</Chip>}
        {item.archived && <Chip className="outline">archived</Chip>}
        <span className="imp-dot" title={`importance ${item.importance.toFixed(2)}`} style={{ background: importanceColor(item.importance) }} />
        {item.created_at && <span className="score">{timeAgo(item.created_at)}</span>}
      </div>
      <div className="mem-content">{item.content}</div>
      <div className="mem-foot">
        {typeof item.score === 'number' && <ScoreBar score={item.score} color={color} />}
        <div className="mem-actions">
          <FeedbackButtons memoryId={item.id} onArchived={onGone} />
          <button className="icon-btn" title="Supersede — replace this belief with an updated one" onClick={onSupersede}>{icons.swap}</button>
          <button className="icon-btn" title="Open details" onClick={onOpen}>{icons.open}</button>
        </div>
      </div>
    </article>
  );
}

function SupersedeDialog({ target, onClose, onDone }: { target: CardItem; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [text, setText] = useState(target.content);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      await supersede(target.id, text.trim());
      toast('Superseded — old memory archived, replacement stored');
      onDone();
    } catch (e) {
      toast((e as Error).message, true);
      setBusy(false);
    }
  };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" onClick={e => e.stopPropagation()} role="dialog" aria-label="Supersede memory">
        <h3>Supersede this memory</h3>
        <p style={{ color: 'var(--muted)', fontSize: '0.92em', marginBottom: 10 }}>
          The old memory is archived (kept, but no longer recalled) and linked to the replacement. Use this when a fact has changed.
        </p>
        <textarea value={text} onChange={e => setText(e.target.value)} autoFocus />
        <div className="dialog-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" onClick={submit} disabled={busy || !text.trim()}>Replace memory</button>
        </div>
      </div>
    </div>
  );
}

function RememberDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const [text, setText] = useState('');
  const [category, setCategory] = useState('general');
  const [scope, setScope] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const r = await remember({ content: text.trim(), category: category.trim() || 'general', scope: scope.trim() || 'shared' });
      toast(r.merged ? 'Merged into an existing near-duplicate' : 'Memory stored');
      onDone();
    } catch (e) {
      toast((e as Error).message, true);
      setBusy(false);
    }
  };
  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" onClick={e => e.stopPropagation()} role="dialog" aria-label="Remember">
        <h3>Remember something</h3>
        <textarea placeholder="What should Engram remember?" value={text} onChange={e => setText(e.target.value)} autoFocus />
        <div style={{ display: 'flex', gap: 8, marginTop: 10 }}>
          <input type="text" placeholder="category (general)" value={category} onChange={e => setCategory(e.target.value)} />
          <input type="text" placeholder="scope (shared)" value={scope} onChange={e => setScope(e.target.value)} />
        </div>
        <div className="dialog-actions">
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn primary" onClick={submit} disabled={busy || !text.trim()}>Store memory</button>
        </div>
      </div>
    </div>
  );
}

function MemoryModal({ id, onClose, onOpenOther, onGone }: {
  id: string; onClose: () => void; onOpenOther: (id: string) => void; onGone: () => void;
}) {
  const toast = useToast();
  const [detail, setDetail] = useState<MemoryDetail | null>(null);
  const [related, setRelated] = useState<RelatedMemory[]>([]);
  const [err, setErr] = useState('');

  useEffect(() => {
    fetchMemory(id).then(setDetail).catch(e => setErr((e as Error).message));
    fetchRelated(id).then(r => setRelated(r.related || [])).catch(() => {});
  }, [id]);

  const doForget = async () => {
    if (!window.confirm('Permanently delete this memory? This cannot be undone.')) return;
    try {
      await forget(id);
      toast('Memory deleted');
      onGone();
    } catch (e) { toast((e as Error).message, true); }
  };

  const meta = detail?.metadata || {};
  const color = detail ? layerColor('', detail.category) : 'var(--teal)';
  return (
    <div className="overlay" onClick={onClose}>
      <div className="dialog" onClick={e => e.stopPropagation()} role="dialog" aria-label="Memory detail">
        {err && <div className="banner danger">{err}</div>}
        {!detail && !err && <Spinner />}
        {detail && (
          <>
            <div className="mem-top" style={{ marginBottom: 10 }}>
              <Chip color={color}>{detail.category}</Chip>
              {Boolean(meta.archived) && <Chip className="outline">archived</Chip>}
              {Boolean(meta.scope) && <Chip className="outline">scope: {String(meta.scope)}</Chip>}
            </div>
            <div className="mem-content" style={{ fontSize: '1.03em' }}>{detail.content}</div>
            <dl className="kv">
              <dt>id</dt><dd className="mono">{detail.id}</dd>
              <dt>importance</dt><dd className="mono">{detail.importance.toFixed(2)}</dd>
              <dt>recalls</dt><dd className="mono">{detail.access_count}</dd>
              <dt>created</dt><dd className="mono">{detail.created_at || '—'}</dd>
              {Boolean(meta.source_agent) && (<><dt>written by</dt><dd className="mono">{String(meta.source_agent)}{meta.source_session ? ` · ${String(meta.source_session)}` : ''}</dd></>)}
              {Boolean(meta.embedding_model) && (<><dt>embedding</dt><dd className="mono">{String(meta.embedding_model)}</dd></>)}
              {Boolean(meta.superseded_by) && (
                <><dt>superseded by</dt><dd><button className="btn sm" onClick={() => onOpenOther(String(meta.superseded_by))}>open replacement</button></dd></>
              )}
              {Boolean(meta.consolidated_into) && (
                <><dt>consolidated into</dt><dd><button className="btn sm" onClick={() => onOpenOther(String(meta.consolidated_into))}>open reflection</button></dd></>
              )}
              {(Number(meta.helpful_count) > 0 || Number(meta.unhelpful_count) > 0) && (
                <><dt>feedback</dt><dd className="mono">+{Number(meta.helpful_count) || 0} / −{Number(meta.unhelpful_count) || 0}</dd></>
              )}
            </dl>
            {related.length > 0 && (
              <>
                <h3 style={{ marginTop: 14 }}>Related</h3>
                <div className="mem-list">
                  {related.slice(0, 5).map(r => (
                    <button key={r.id} className="mem-card" style={{ textAlign: 'left', cursor: 'pointer', '--mem-color': layerColor('', r.category) } as React.CSSProperties}
                      onClick={() => onOpenOther(r.id)}>
                      <div className="mem-top"><Chip color={layerColor('', r.category)}>{r.category.replace(/^L[345]_/, '')}</Chip><ScoreBar score={r.score} /></div>
                      <div className="mem-content" style={{ fontSize: '0.94em' }}>{r.content.slice(0, 180)}{r.content.length > 180 ? '…' : ''}</div>
                    </button>
                  ))}
                </div>
              </>
            )}
            <div className="dialog-actions">
              <FeedbackButtons memoryId={detail.id} />
              <button className="btn danger sm" onClick={doForget}>Delete</button>
              <button className="btn sm" onClick={onClose}>Close</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
