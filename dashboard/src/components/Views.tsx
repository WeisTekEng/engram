import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchGraph, fetchTimeline, fetchHotCache } from '../api';
import type { GraphResponse, TimelineEntry } from '../api';
import { initForce, tickForce } from '../graph';
import type { ForceState, GraphNode } from '../graph';
import { Chip, Spinner, Empty, layerColor, importanceColor, timeAgo } from './common';

const LAYER_HEX: Record<string, string> = {
  '1': '#fb923c', hot: '#fb923c',
  '2': '#2dd4bf', semantic: '#2dd4bf', memory: '#2dd4bf',
  '3': '#38bdf8', procedural: '#38bdf8',
  '4': '#a78bfa', episodic: '#a78bfa',
  '5': '#e8c468', reflection: '#e8c468',
};

function nodeColor(n: GraphNode): string {
  const key = String(n.layer || '').toLowerCase();
  for (const [k, v] of Object.entries(LAYER_HEX)) {
    if (key === k || key.includes(k)) return v;
  }
  if (n.category?.startsWith('L3_')) return LAYER_HEX['3'];
  if (n.category?.startsWith('L4_')) return LAYER_HEX['4'];
  if (n.category?.startsWith('L5_')) return LAYER_HEX['5'];
  return LAYER_HEX['2'];
}

export function GraphPage({ openMemory }: { openMemory: (id: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef<ForceState | null>(null);
  const rafRef = useRef(0);
  const [data, setData] = useState<GraphResponse | null>(null);
  const [err, setErr] = useState('');
  const [hover, setHover] = useState<GraphNode | null>(null);

  useEffect(() => {
    fetchGraph().then(setData).catch(e => setErr((e as Error).message));
  }, []);

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    const st = stateRef.current;
    if (!canvas || !st) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, st.width, st.height);

    ctx.lineWidth = 0.6;
    st.edges.forEach(e => {
      const a = st.nodes.find(n => n.id === e.source);
      const b = st.nodes.find(n => n.id === e.target);
      if (!a || !b) return;
      ctx.strokeStyle = `rgba(45, 212, 191, ${Math.min(0.35, 0.06 + e.strength * 0.12)})`;
      ctx.beginPath();
      ctx.moveTo(a.x || 0, a.y || 0);
      ctx.lineTo(b.x || 0, b.y || 0);
      ctx.stroke();
    });

    st.nodes.forEach(n => {
      const r = 3 + n.importance * 5;
      ctx.fillStyle = nodeColor(n);
      ctx.globalAlpha = n === hover ? 1 : 0.85;
      ctx.beginPath();
      ctx.arc(n.x || 0, n.y || 0, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.globalAlpha = 1;
    });

    if (hover) {
      const label = hover.label.slice(0, 70);
      ctx.font = '12px JetBrains Mono, monospace';
      const w = ctx.measureText(label).width + 16;
      const x = Math.min((hover.x || 0) + 12, st.width - w - 8);
      const y = Math.max((hover.y || 0) - 30, 8);
      ctx.fillStyle = 'rgba(21, 32, 41, 0.95)';
      ctx.strokeStyle = '#223240';
      ctx.beginPath();
      ctx.roundRect(x, y, w, 24, 6);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#d9e4e9';
      ctx.fillText(label, x + 8, y + 16);
    }
  }, [hover]);

  // (Re)start the sim when data arrives / size changes
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !data || data.nodes.length === 0) return;
    const setup = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      canvas.width = rect.width * dpr;
      canvas.height = rect.height * dpr;
      stateRef.current = initForce(
        data.nodes.map(n => ({ ...n })), data.edges, rect.width, rect.height);
      const loop = () => {
        const st = stateRef.current;
        if (!st) return;
        const alpha = tickForce(st);
        draw();
        if (alpha >= st.alphaMin) rafRef.current = requestAnimationFrame(loop);
      };
      cancelAnimationFrame(rafRef.current);
      rafRef.current = requestAnimationFrame(loop);
    };
    setup();
    const ro = new ResizeObserver(setup);
    ro.observe(canvas);
    return () => { cancelAnimationFrame(rafRef.current); ro.disconnect(); };
  }, [data, draw]);

  useEffect(() => { draw(); }, [hover, draw]);

  const onMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const st = stateRef.current;
    const canvas = canvasRef.current;
    if (!st || !canvas) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    let best: GraphNode | null = null;
    let bd = 14;
    st.nodes.forEach(n => {
      const d = Math.hypot((n.x || 0) - mx, (n.y || 0) - my);
      if (d < bd) { bd = d; best = n; }
    });
    setHover(best);
  };

  if (err) return <div className="banner danger">{err}</div>;
  if (!data) return <Spinner />;

  return (
    <>
      <div className="page-head">
        <div className="page-title">Knowledge graph</div>
        <div className="page-sub">{data.node_count} memories · {data.edge_count} semantic links — click a node to open it</div>
      </div>
      {data.nodes.length === 0
        ? <Empty title="No graph yet">Store a few memories and links will appear as similarities form.</Empty>
        : (
          <div className="graph-wrap">
            <canvas
              ref={canvasRef}
              className="graph-canvas"
              onMouseMove={onMove}
              onMouseLeave={() => setHover(null)}
              onClick={() => { if (hover) openMemory(hover.id); }}
              style={{ cursor: hover ? 'pointer' : 'default' }}
            />
            <div className="graph-legend">
              {[['L1 hot', '1'], ['L2 semantic', '2'], ['L3 procedural', '3'], ['L4 episodic', '4'], ['L5 reflection', '5']].map(([label, k]) => (
                <span key={k}><i style={{ background: LAYER_HEX[k] }} />{label}</span>
              ))}
            </div>
          </div>
        )}
    </>
  );
}

// ── Timeline ───────────────────────────────────────────────────────

export function TimelinePage({ openMemory }: { openMemory: (id: string) => void }) {
  const [entries, setEntries] = useState<TimelineEntry[] | null>(null);
  const [hot, setHot] = useState<string[]>([]);
  const [err, setErr] = useState('');

  useEffect(() => {
    fetchTimeline().then(t => setEntries(t.entries || [])).catch(e => setErr((e as Error).message));
    fetchHotCache().then(h => setHot(h.items || [])).catch(() => {});
  }, []);

  const grouped = useMemo(() => {
    const g = new Map<string, TimelineEntry[]>();
    (entries || []).forEach(e => {
      const day = e.created_at ? new Date(e.created_at).toDateString() : 'Undated';
      if (!g.has(day)) g.set(day, []);
      g.get(day)!.push(e);
    });
    return [...g.entries()];
  }, [entries]);

  if (err) return <div className="banner danger">{err}</div>;
  if (!entries) return <Spinner />;

  return (
    <>
      <div className="page-head">
        <div className="page-title">Timeline</div>
        <div className="page-sub">What Engram has been forming, newest first</div>
      </div>

      {hot.length > 0 && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="day-head" style={{ margin: '0 0 8px' }}>L1 · hot cache — this session</div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {hot.slice(-6).reverse().map((h, i) => (
              <div key={i} className="mem-content" style={{ fontSize: '0.92em', color: 'var(--muted)', borderLeft: '2px solid var(--l1)', paddingLeft: 10 }}>{h}</div>
            ))}
          </div>
        </div>
      )}

      {grouped.length === 0 && <Empty title="No memories yet" />}
      {grouped.map(([day, items]) => (
        <div key={day}>
          <div className="day-head">{day}</div>
          <div className="mem-list">
            {items.map(e => (
              <button
                key={e.id}
                className="mem-card"
                style={{ textAlign: 'left', cursor: 'pointer', '--mem-color': layerColor('', e.category) } as React.CSSProperties}
                onClick={() => openMemory(e.id)}
              >
                <div className="mem-top">
                  <Chip color={layerColor('', e.category)}>{e.category.replace(/^L[345]_/, '')}</Chip>
                  {e.profile && e.profile !== 'default' && <Chip className="outline">{e.profile}</Chip>}
                  <span className="imp-dot" style={{ background: importanceColor(e.importance) }} />
                  <span className="score">{timeAgo(e.created_at)}</span>
                </div>
                <div className="mem-content" style={{ fontSize: '0.95em' }}>
                  {e.content.slice(0, 240)}{e.content.length > 240 ? '…' : ''}
                </div>
              </button>
            ))}
          </div>
        </div>
      ))}
    </>
  );
}
