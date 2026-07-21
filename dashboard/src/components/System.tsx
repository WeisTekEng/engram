import { useCallback, useEffect, useState } from 'react';
import {
  fetchHealth, fetchMetrics, fetchTrust,
  runConsolidate, runSummarize, runSnapshot, runSkillsIndex,
} from '../api';
import type { Health, MetricsData, TrustProfile, SummarizeReport } from '../api';
import { Chip, Spinner, Empty, useToast, LAYER_COLORS } from './common';

// ── Health ─────────────────────────────────────────────────────────

export function HealthPage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [err, setErr] = useState('');

  const refresh = useCallback(() => {
    fetchHealth().then(h => { setHealth(h); setErr(''); }).catch(e => setErr((e as Error).message));
  }, []);
  useEffect(() => { refresh(); const i = setInterval(refresh, 10_000); return () => clearInterval(i); }, [refresh]);

  if (err) return <div className="banner danger"><b>Engram is unreachable.</b>&nbsp;{err}</div>;
  if (!health) return <Spinner />;

  const checks = health.checks || {};
  const emb = checks.embedding_model as Record<string, string> | undefined;
  const mismatch = emb?.status === 'mismatch';
  const uptime = formatUptime(health.uptime_seconds);

  return (
    <>
      <div className="page-head">
        <div className="page-title">Health</div>
        <div className="page-sub">Live probes, refreshed every 10 seconds</div>
      </div>

      {mismatch && (
        <div className="banner">
          <div>
            <b>Embedding model mismatch.</b> The index was built with <code>{emb?.index_model}</code> but
            the server is running <code>{emb?.current_model}</code> — similarity scores are unreliable
            until you migrate: <code>python scripts/reembed.py</code>
          </div>
        </div>
      )}

      <div className="stat-grid">
        <div className="stat"><div className="stat-label">Status</div>
          <div className={`stat-value ${health.status === 'ok' ? 'ok' : 'warn'}`}>{health.status}</div></div>
        <div className="stat"><div className="stat-label">Memories</div>
          <div className="stat-value">{health.total_memories}</div></div>
        <div className="stat"><div className="stat-label">Uptime</div>
          <div className="stat-value">{uptime}</div></div>
        <div className="stat"><div className="stat-label">Dedup merges</div>
          <div className="stat-value">{health.dedup?.merged_total ?? 0}</div></div>
      </div>

      <div className="card">
        {Object.entries(checks).map(([name, c]) => {
          const status = String((c as Record<string, unknown>).status ?? ((c as Record<string, unknown>).thread_alive || !(c as Record<string, unknown>).enabled ? 'ok' : 'error'));
          const good = status === 'ok';
          const detail = Object.entries(c as Record<string, unknown>)
            .filter(([k]) => k !== 'status')
            .map(([k, v]) => `${k}: ${String(v)}`)
            .join('  ·  ');
          return (
            <div className="check-row" key={name}>
              <span className="check-dot" style={{ background: good ? 'var(--ok)' : status === 'mismatch' ? 'var(--warn)' : 'var(--danger)' }} />
              <span className="check-name">{name.replace(/_/g, ' ')}</span>
              <span className="check-detail">{detail}</span>
            </div>
          );
        })}
      </div>

      <div className="card">
        <table className="data">
          <thead><tr><th>Layer</th><th>Purpose</th><th style={{ textAlign: 'right' }}>Count</th></tr></thead>
          <tbody>
            {Object.entries(health.layers || {}).map(([n, l]) => (
              <tr key={n}>
                <td><Chip color={LAYER_COLORS[n]}>L{n} {l.name}</Chip></td>
                <td style={{ color: 'var(--muted)' }}>{LAYER_PURPOSE[n]}</td>
                <td className="mono" style={{ textAlign: 'right' }}>{l.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

const LAYER_PURPOSE: Record<string, string> = {
  '1': 'Hot cache — this session\'s working set, volatile',
  '2': 'Semantic index — durable facts and preferences',
  '3': 'Procedural — how-to knowledge, promoted by use',
  '4': 'Episodic — what happened; raw material for reflections',
  '5': 'Reflections — distilled long-term insight',
};

function formatUptime(s: number): string {
  if (s >= 86400) return `${(s / 86400).toFixed(1)}d`;
  if (s >= 3600) return `${(s / 3600).toFixed(1)}h`;
  return `${Math.round(s / 60)}m`;
}

// ── Metrics ────────────────────────────────────────────────────────

export function MetricsPage() {
  const [m, setM] = useState<MetricsData | null>(null);
  const [err, setErr] = useState('');
  useEffect(() => {
    const load = () => fetchMetrics().then(d => { setM(d); setErr(''); }).catch(e => setErr((e as Error).message));
    load(); const i = setInterval(load, 15_000); return () => clearInterval(i);
  }, []);

  if (err) return <div className="banner danger">{err}</div>;
  if (!m) return <Spinner />;

  const r = m.recall || ({} as MetricsData['recall']);
  const errors = Object.entries(m.errors || {});
  const endpoints = Object.entries(m.endpoints || {}).sort((a, b) => b[1] - a[1]).slice(0, 10);

  return (
    <>
      <div className="page-head">
        <div className="page-title">Metrics</div>
        <div className="page-sub">Recall quality and traffic since last restart</div>
      </div>

      <div className="stat-grid">
        <div className="stat"><div className="stat-label">Recalls</div><div className="stat-value">{r.total_queries ?? 0}</div></div>
        <div className="stat"><div className="stat-label">Hit rate</div>
          <div className={`stat-value ${(r.hit_rate ?? 0) >= 0.7 ? 'ok' : 'warn'}`}>{Math.round((r.hit_rate ?? 0) * 100)}<small>%</small></div></div>
        <div className="stat"><div className="stat-label">Median score</div><div className="stat-value">{(r.median_score ?? 0).toFixed(2)}</div></div>
        <div className="stat"><div className="stat-label">Stores / merged</div>
          <div className="stat-value">{m.remember?.remember_total ?? 0}<small> / {m.remember?.remember_merged ?? 0}</small></div></div>
        <div className="stat"><div className="stat-label">Req/min</div><div className="stat-value">{m.request_rate_1m ?? 0}</div></div>
      </div>

      <div className="split">
        <div className="card">
          <h3 style={{ fontFamily: 'var(--display)', fontSize: '0.95em', color: 'var(--bright)', marginBottom: 8 }}>Recent queries</h3>
          {(r.recent_queries || []).length === 0 && <Empty title="No queries yet" />}
          <table className="data"><tbody>
            {(r.recent_queries || []).slice(0, 10).map((q, i) => (
              <tr key={i}>
                <td style={{ maxWidth: 260, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{q.query}</td>
                <td className="mono" style={{ color: 'var(--muted)' }}>{q.count} hits</td>
                <td className="mono" style={{ color: 'var(--faint)' }}>{q.top_score?.toFixed?.(2)}</td>
              </tr>
            ))}
          </tbody></table>
        </div>

        <div className="card">
          <h3 style={{ fontFamily: 'var(--display)', fontSize: '0.95em', color: 'var(--bright)', marginBottom: 8 }}>Busiest endpoints</h3>
          <table className="data"><tbody>
            {endpoints.map(([p, c]) => (
              <tr key={p}><td className="mono">{p}</td><td className="mono" style={{ textAlign: 'right', color: 'var(--muted)' }}>{c}</td></tr>
            ))}
          </tbody></table>
          {errors.length > 0 && (
            <>
              <h3 style={{ fontFamily: 'var(--display)', fontSize: '0.95em', color: 'var(--danger)', margin: '14px 0 8px' }}>Errors</h3>
              <table className="data"><tbody>
                {errors.map(([k, v]) => (
                  <tr key={k}><td className="mono" style={{ color: 'var(--danger)' }}>{k}</td><td className="mono" style={{ textAlign: 'right' }}>{v}</td></tr>
                ))}
              </tbody></table>
            </>
          )}
        </div>
      </div>
    </>
  );
}

// ── Maintenance ────────────────────────────────────────────────────

export function MaintenancePage() {
  const toast = useToast();
  const [busy, setBusy] = useState('');
  const [summary, setSummary] = useState<SummarizeReport | null>(null);
  const [lastResult, setLastResult] = useState<Record<string, unknown> | null>(null);
  const [trust, setTrust] = useState<TrustProfile[]>([]);

  useEffect(() => { fetchTrust().then(t => setTrust(t.profiles || [])).catch(() => {}); }, []);

  const run = async (name: string, fn: () => Promise<Record<string, unknown>>, doneMsg: string) => {
    setBusy(name);
    try {
      const out = await fn();
      setLastResult(out);
      toast(doneMsg);
    } catch (e) { toast((e as Error).message, true); }
    finally { setBusy(''); }
  };

  const dryRunSummarize = async () => {
    setBusy('summarize-dry');
    try {
      const rep = await runSummarize(true);
      setSummary(rep);
      if (!rep.llm_configured) toast('No LLM configured — set ENGRAM_LLM_URL on the server', true);
      else if (rep.clusters.length === 0) toast('No episode clusters ready to consolidate yet');
    } catch (e) { toast((e as Error).message, true); }
    finally { setBusy(''); }
  };

  const applySummarize = async () => {
    setBusy('summarize');
    try {
      const rep = await runSummarize(false);
      setSummary(rep);
      toast(`Created ${rep.reflections_created} reflection(s), archived ${rep.episodes_archived} episode(s)`);
    } catch (e) { toast((e as Error).message, true); }
    finally { setBusy(''); }
  };

  return (
    <>
      <div className="page-head">
        <div className="page-title">Maintenance</div>
        <div className="page-sub">Consolidation, backups, and index upkeep</div>
      </div>

      <div className="card">
        <h3 style={{ fontFamily: 'var(--display)', color: 'var(--bright)', fontSize: '0.98em', marginBottom: 4 }}>Distill episodes into reflections</h3>
        <p style={{ color: 'var(--muted)', fontSize: '0.9em', marginBottom: 12 }}>
          Clusters of settled L4 episodes are compressed into single L5 reflections by the configured LLM.
          Preview first — the dry run shows what would be consolidated without changing anything.
        </p>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn" onClick={dryRunSummarize} disabled={!!busy}>{busy === 'summarize-dry' ? 'Previewing…' : 'Preview (dry run)'}</button>
          <button className="btn primary" onClick={applySummarize}
            disabled={!!busy || !summary || !summary.llm_configured || summary.clusters.length === 0}>
            {busy === 'summarize' ? 'Consolidating…' : 'Consolidate now'}
          </button>
        </div>
        {summary && summary.clusters.length > 0 && (
          <table className="data" style={{ marginTop: 12 }}>
            <thead><tr><th>Episode cluster</th><th style={{ textAlign: 'right' }}>Episodes</th></tr></thead>
            <tbody>
              {summary.clusters.map(c => (
                <tr key={c.category}>
                  <td><Chip color="var(--l4)">{c.category.replace(/^L4_/, '')}</Chip></td>
                  <td className="mono" style={{ textAlign: 'right' }}>{c.episodes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h3 style={{ fontFamily: 'var(--display)', color: 'var(--bright)', fontSize: '0.98em', marginBottom: 10 }}>Housekeeping</h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" disabled={!!busy}
            onClick={() => run('tick', runConsolidate, 'Decay/promotion tick complete')}>
            {busy === 'tick' ? 'Running…' : 'Run decay & promotion tick'}
          </button>
          <button className="btn" disabled={!!busy}
            onClick={() => run('snapshot', runSnapshot as () => Promise<Record<string, unknown>>, 'Snapshot written')}>
            {busy === 'snapshot' ? 'Writing…' : 'Snapshot now'}
          </button>
          <button className="btn" disabled={!!busy}
            onClick={() => run('skills', runSkillsIndex, 'Skill index refreshed')}>
            {busy === 'skills' ? 'Indexing…' : 'Reindex skills'}
          </button>
        </div>
        {lastResult && <pre className="json">{JSON.stringify(lastResult, null, 2)}</pre>}
      </div>

      {trust.length > 0 && (
        <div className="card">
          <h3 style={{ fontFamily: 'var(--display)', color: 'var(--bright)', fontSize: '0.98em', marginBottom: 8 }}>Profiles</h3>
          <table className="data">
            <thead><tr><th>Profile</th><th>Memories</th><th>Avg importance</th><th>Avg recalls</th></tr></thead>
            <tbody>
              {trust.map(p => (
                <tr key={p.name}>
                  <td>{p.name}</td>
                  <td className="mono">{p.count}</td>
                  <td className="mono">{p.avg_importance?.toFixed?.(2)}</td>
                  <td className="mono">{p.avg_recalls?.toFixed?.(1)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
