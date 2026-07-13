import { useState, useEffect, useCallback } from 'react';
import type { ProfileInfo } from './api';
import {
  fetchHealth, fetchStats, fetchSkills, searchSkills, searchMemories,
  fetchProcedures, searchProcedures,
  fetchEpisodes, searchEpisodes,
  fetchReflections, searchReflections,
  fetchMetrics, fetchHotCache,
  searchMemoriesFull, forgetMemory,
  fetchProfiles, fetchEntities,
} from './api';
import './App.css';

type Tab = 'overview' | 'layer1' | 'layer2' | 'layer3' | 'layer4' | 'layer5' | 'skills' | 'profile' | 'synthesize' | 'metrics' | 'search' | 'graph' | 'trust' | 'timeline' | 'how';

export default function App() {
  const [tab, setTab] = useState<Tab>('overview');
  const [fontScale, setFontScale] = useState(() => localStorage.getItem('hermes-font-size') || 'large');
  const [selectedMemory, setSelectedMemory] = useState<any>(null);
  const [activeProfile, setActiveProfile] = useState<string>('');
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);

  useEffect(() => {
    document.documentElement.setAttribute('data-font', fontScale);
  }, [fontScale]);

  useEffect(() => {
    fetchProfiles().then(p => { setProfiles(p); });
  }, []);

  const handleForget = async (id: string) => {
    try {
      await forgetMemory(id);
      setSelectedMemory(null);
    } catch (e: any) {
      console.error('forget failed', e);
    }
  };

  return (
    <div className="app">
      <header className="app-header">
        <h1>🧠 Engram</h1>
        <div className="font-controls">
          <button className={fontScale === 'small' ? 'active' : ''} onClick={() => { setFontScale('small'); localStorage.setItem('hermes-font-size', 'small'); }}>S</button>
          <button className={fontScale === 'medium' ? 'active' : ''} onClick={() => { setFontScale('medium'); localStorage.setItem('hermes-font-size', 'medium'); }}>M</button>
          <button className={fontScale === 'large' ? 'active' : ''} onClick={() => { setFontScale('large'); localStorage.setItem('hermes-font-size', 'large'); }}>L</button>
        </div>
      </header>
      
      <nav className="tabs">
        {([
          ['overview', 'Overview'],
          ['layer1', 'L1 Hot'],
          ['layer2', 'L2 Semantic'],
          ['layer3', 'L3 Procedural'],
          ['layer4', 'L4 Episodic'],
          ['layer5', 'L5 Reflect'],
          ['skills', 'Skills'],
          ['profile', '👤 Profile'],
          ['synthesize', '🧠 Synth'],
          ['metrics', 'Metrics'],
          ['search', '🔍'],
          ['graph', '🕸️ Graph'],
          ['trust', '📊 Trust'],
          ['timeline', '📅 Timeline'],
          ['how', 'How'],
        ] as [Tab, string][]).map(([t, label]) => (
          <button key={t} className={`tab ${tab === t ? 'active' : ''}`} onClick={() => setTab(t)}>
            {label}
          </button>
        ))}
        <select
          className="profile-select"
          value={activeProfile}
          onChange={e => setActiveProfile(e.target.value)}
          title="Filter by profile"
        >
          <option value="">🌐 All profiles</option>
          {profiles.map(p => (
            <option key={p.name} value={p.name}>👤 {p.name} ({p.memory_count})</option>
          ))}
        </select>
      </nav>

      <main className="content">
        {tab === 'overview' && <OverviewPanel />}
        {tab === 'layer1' && <Layer1Panel />}
        {tab === 'layer2' && <Layer2Panel />}
        {tab === 'layer3' && <Layer3Panel />}
        {tab === 'layer4' && <Layer4Panel />}
        {tab === 'layer5' && <Layer5Panel />}
        {tab === 'skills' && <SkillsPanel />}
        {tab === 'profile' && <ProfilePanel setSelectedMemory={setSelectedMemory} />}
        {tab === 'synthesize' && <SynthesizePanel />}
        {tab === 'metrics' && <MetricsPanel />}
        {tab === 'search' && <SearchPanel setSelectedMemory={setSelectedMemory} activeProfile={activeProfile} />}
        {tab === 'graph' && <KnowledgeGraphPanel setSelectedMemory={setSelectedMemory} activeProfile={activeProfile} />}
        {tab === 'trust' && <TrustScoringPanel setSelectedMemory={setSelectedMemory} activeProfile={activeProfile} />}
        {tab === 'timeline' && <SessionTimelinePanel setSelectedMemory={setSelectedMemory} />}
        {tab === 'how' && <HowPanel />}
      </main>

      {selectedMemory && (
        <MemoryDetailModal
          memory={selectedMemory}
          onClose={() => setSelectedMemory(null)}
          onForget={handleForget}
        />
      )}
    </div>
  );
}

// ── Overview ──

function OverviewPanel() {
  const [health, setHealth] = useState<any>(null);
  const [stats, setStats] = useState<any>(null);
  const [metrics, setMetrics] = useState<any>(null);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      const [h, s, m] = await Promise.all([fetchHealth(), fetchStats(), fetchMetrics()]);
      setHealth(h); setStats(s); setMetrics(m); setError('');
    } catch (e: any) { setError(e.message); }
  }, []);

  useEffect(() => { refresh(); const i = setInterval(refresh, 10000); return () => clearInterval(i); }, [refresh]);

  if (error) return <div className="card error">⚠️ {error}</div>;
  if (!health || !stats) return <div className="card loading">Loading...</div>;

  const layers = health.layers as Record<string, {name: string; count: number}>;
  const recall = metrics?.recall || {};
  const rem = metrics?.remember || {};
  const skillSearch = metrics?.skill_search || {};
  const skillIdx = metrics?.skill_index || {};
  const layerOps = metrics?.layer_operations || {};
  const dedup = health.dedup || {};
  const recentQueries = recall.recent_queries || [];
  const catDist = recall.category_distribution || {};
  const opEntries = Object.entries(layerOps) as [string, number][];

  return (
    <div className="panel">
      <div className="status-bar">
        <div className="status-card">
          <div className="status-label">Status</div>
          <div className={`status-value ${health.status === 'ok' ? 'green' : 'orange'}`}>{health.status}</div>
        </div>
        <div className="status-card">
          <div className="status-label">Memories</div>
          <div className="status-value accent">{health.total_memories}</div>
        </div>
        <div className="status-card">
          <div className="status-label">Uptime</div>
          <div className="status-value accent">{Math.floor(health.uptime_seconds / 60)}m {health.uptime_seconds % 60}s</div>
        </div>
        <div className="status-card">
          <div className="status-label">Requests/min</div>
          <div className="status-value accent">{metrics?.request_rate_1m ?? 0}</div>
        </div>
        <div className="status-card">
          <div className="status-label">Dedup Merges</div>
          <div className="status-value accent">{dedup.merged_total ?? 0}</div>
        </div>
      </div>

      <div className="overview-section">
        <h3>📚 Layer Distribution</h3>
        <div className="layer-grid">
          {['1','2','3','4','5'].map(l => (
            <div key={l} className="layer-card">
              <div className="layer-card-value">{layers?.[l]?.count ?? 0}</div>
              <div className="layer-card-label">L{l}: {layers?.[l]?.name ?? '\u2014'}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="overview-grid">
        <div className="card">
          <h3>🔍 Recall</h3>
          <div className="mini-metrics">
            <div className="mini-box">
              <div className="mini-value">{recall.total_queries ?? 0}</div>
              <div className="mini-label">Total</div>
            </div>
            <div className="mini-box">
              <div className={`mini-value ${(recall.hit_rate ?? 0) >= 0.7 ? 'green' : (recall.hit_rate ?? 0) >= 0.4 ? 'orange' : 'red'}`}>{((recall.hit_rate ?? 0) * 100).toFixed(0)}%</div>
              <div className="mini-label">Hit Rate</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{recall.hits ?? 0}</div>
              <div className="mini-label">Hits</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{recall.misses ?? 0}</div>
              <div className="mini-label">Misses</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{(recall.avg_score ?? 0).toFixed(3)}</div>
              <div className="mini-label">Avg Score</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{(recall.min_score ?? 0).toFixed(2)}</div>
              <div className="mini-label">Min</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{(recall.max_score ?? 0).toFixed(2)}</div>
              <div className="mini-label">Max</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{(recall.median_score ?? 0).toFixed(3)}</div>
              <div className="mini-label">Median</div>
            </div>
          </div>
          {Object.keys(catDist).length > 0 && (
            <>
              <h4>Top Categories</h4>
              <div className="mini-cats">
                {Object.entries(catDist).sort(([,a]:any,[,b]:any) => b - a).slice(0, 8).map(([cat, count]: [string, any]) => (
                  <div key={cat} className="mini-cat">
                    <span className="mini-cat-name">{cat}</span>
                    <span className="mini-cat-count">{count}</span>
                  </div>
                ))}
              </div>
            </>
          )}
          {recentQueries.length > 0 && (
            <>
              <h4>Recent Queries</h4>
              <div className="mini-log">
                {recentQueries.slice(0, 8).map((q: any, i: number) => (
                  <div key={i} className="mini-log-row">
                    <span className="mini-log-q">{q.query}</span>
                    <span className="mini-log-meta">{q.count}h {'\u00b7'} {(q.top_score ?? 0).toFixed(2)}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>

        <div className="card">
          <h3>⚡ Activity</h3>
          <div className="mini-metrics">
            <div className="mini-box">
              <div className="mini-value">{rem.remember_total ?? 0}</div>
              <div className="mini-label">Memories Stored</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{rem.remember_merged ?? 0}</div>
              <div className="mini-label">Merged (dedup)</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{skillSearch.total_skill_searches ?? 0}</div>
              <div className="mini-label">Skill Searches</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{skillIdx.total_index_ops ?? 0}</div>
              <div className="mini-label">Index Ops</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{skillIdx.avg_indexed ?? 0}</div>
              <div className="mini-label">Avg Indexed</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{skillIdx.avg_duration_sec ?? 0}s</div>
              <div className="mini-label">Avg Index Dur</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{health.layers?.['1']?.count ?? 0}</div>
              <div className="mini-label">Hot Cache</div>
            </div>
            <div className="mini-box">
              <div className="mini-value">{`${stats.semantic_index.embedding_dims}d`}</div>
              <div className="mini-label">Embed Dims</div>
            </div>
          </div>

          {opEntries.length > 0 && (
            <>
              <h4>Layer Operations</h4>
              <div className="mini-cats">
                {opEntries.slice(0, 8).map(([op, count]) => (
                  <div key={op} className="mini-cat">
                    <span className="mini-cat-name">{op}</span>
                    <span className="mini-cat-count">{count}</span>
                  </div>
                ))}
              </div>
            </>
          )}

          {skillSearch.recent_skill_searches?.length > 0 && (
            <>
              <h4>Recent Skill Searches</h4>
              <div className="mini-log">
                {skillSearch.recent_skill_searches.slice(0, 5).map((q: any, i: number) => (
                  <div key={i} className="mini-log-row">
                    <span className="mini-log-q">{q.query}</span>
                    <span className="mini-log-meta">{q.count}h {'\u00b7'} {(q.top_score ?? 0).toFixed(2)}</span>
                  </div>
                ))}
              </div>
            </>
          )}

          {health.metrics?.errors && Object.keys(health.metrics.errors).length > 0 && (
            <>
              <h4>⚠️ Errors</h4>
              <div className="mini-cats">
                {Object.entries(health.metrics.errors).map(([type, count]: [string, any]) => (
                  <div key={type} className="mini-cat">
                    <span className="mini-cat-name">{type}</span>
                    <span className="mini-cat-count">{count}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// ── Layer 1 ──

function Layer1Panel() {
  const [items, setItems] = useState<string[]>([]);
  const [total, setTotal] = useState(0);
  useEffect(() => { fetchHotCache().then(d => { setItems(d.items); setTotal(d.total); }).catch(() => {}); }, []);
  return (
    <div className="panel">
      <div className="card">
        <h2>Layer 1: Hot Cache</h2>
        <p className="muted">Always-injected, high-priority context (showing {items.length} of {total} total)</p>
        {items.length ? <ul className="item-list">{items.map((m, i) => <li key={i}>{m}</li>)}</ul> : <p className="muted">Empty</p>}
      </div>
    </div>
  );
}

// ── Layer 2 ──

function Layer2Panel() {
  const [stats, setStats] = useState<any>(null);
  useEffect(() => { fetchStats().then(setStats).catch(() => {}); }, []);
  if (!stats) return <div className="card loading">Loading...</div>;
  return (
    <div className="panel">
      <div className="card">
        <h2>Layer 2: Semantic Index</h2>
        <div className="stat"><span>Total Indexed</span><span>{stats.semantic_index.total_memories}</span></div>
        <div className="stat"><span>Categories</span><span>{stats.semantic_index.categories.join(', ') || 'none'}</span></div>
        <div className="stat"><span>Model</span><span>{stats.semantic_index.embedding_model}</span></div>
        <div className="stat"><span>Dim/Persist</span><span className="path">{stats.semantic_index.embedding_dims}d {'\u00b7'} {stats.semantic_index.persist_dir}</span></div>
      </div>
    </div>
  );
}

// ── Layer 3: Procedural ──

function Layer3Panel() {
  const [procedures, setProcedures] = useState<any[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchProcedures().then(d => { setProcedures(d.procedures || []); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  const doSearch = async () => {
    if (!query.trim()) { setResults([]); return; }
    setResults(await searchProcedures(query));
  };

  const display = results.length ? results : procedures;

  return (
    <div className="panel">
      <div className="card">
        <h2>Layer 3: Procedural Memory</h2>
        <p className="muted">Workflows and how-to procedures</p>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search procedures..." />
          <button onClick={doSearch}>Search</button>
        </div>
        {loading ? <p className="loading">Loading...</p> : display.length === 0 ? <p className="muted">No procedures yet</p> :
          <div className="layer-list">
            {display.map((p, i) => (
              <div key={i} className="layer-item">
                <div className="layer-item-header">
                  <strong>{p.name}</strong>
                  {p.score && <span className="badge">{p.score.toFixed(2)}</span>}
                </div>
                <div className="layer-item-meta">{p.domain}</div>
                <div className="layer-item-desc">{p.content?.slice(0, 200)}</div>
                {p.steps && <div className="layer-item-steps">{p.steps}</div>}
              </div>
            ))}
          </div>}
      </div>
    </div>
  );
}

// ── Layer 4: Episodic ──

function Layer4Panel() {
  const [episodes, setEpisodes] = useState<any[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchEpisodes().then(d => { setEpisodes(d.episodes || []); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  const doSearch = async () => {
    if (!query.trim()) { setResults([]); return; }
    setResults(await searchEpisodes(query));
  };

  const display = results.length ? results : episodes;

  return (
    <div className="panel">
      <div className="card">
        <h2>Layer 4: Episodic Memory</h2>
        <p className="muted">Session summaries and key events</p>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search episodes..." />
          <button onClick={doSearch}>Search</button>
        </div>
        {loading ? <p className="loading">Loading...</p> : display.length === 0 ? <p className="muted">No episodes yet</p> :
          <div className="layer-list">
            {display.map((e, i) => (
              <div key={i} className="layer-item">
                <div className="layer-item-header">
                  <strong>{e.title || `Episode ${i + 1}`}</strong>
                  {e.score && <span className="badge">{e.score.toFixed(2)}</span>}
                </div>
                {(e.timestamp || e.outcome) && <div className="layer-item-meta">{e.timestamp}{e.timestamp && e.outcome ? ' \u00b7 ' : ''}{e.outcome}</div>}
                <div className="layer-item-desc">{e.content?.slice(0, 200)}</div>
                {e.tags && e.tags.length > 0 && <div className="layer-item-tags">{e.tags.split(',').map((t: string) => <span key={t} className="tag">{t.trim()}</span>)}</div>}
              </div>
            ))}
          </div>}
      </div>
    </div>
  );
}

// ── Layer 5: Reflective ──

function Layer5Panel() {
  const [reflections, setReflections] = useState<any[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchReflections().then(d => { setReflections(d.reflections || []); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  const doSearch = async () => {
    if (!query.trim()) { setResults([]); return; }
    setResults(await searchReflections(query));
  };

  const display = results.length ? results : reflections;

  return (
    <div className="panel">
      <div className="card">
        <h2>Layer 5: Meta/Reflective</h2>
        <p className="muted">Self-improvement insights and learnings</p>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search reflections..." />
          <button onClick={doSearch}>Search</button>
        </div>
        {loading ? <p className="loading">Loading...</p> : display.length === 0 ? <p className="muted">No reflections yet</p> :
          <div className="layer-list">
            {display.map((r, i) => (
              <div key={i} className="layer-item reflection">
                <div className="layer-item-header">
                  <strong>{r.topic}</strong>
                  {r.score && <span className="badge">{r.score.toFixed(2)}</span>}
                </div>
                <div className="layer-item-desc">{r.content?.slice(0, 200)}</div>
                {r.insight && <div className="reflection-insight">{'\uD83D\uDCA1'} {r.insight}</div>}
                {r.action && <div className="reflection-action">{'\u2192'} {r.action}</div>}
                <div className="layer-item-meta">Success: {r.success}</div>
              </div>
            ))}
          </div>}
      </div>
    </div>
  );
}

// ── Skills ──

function SkillsPanel() {
  const [skills, setSkills] = useState<any[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetchSkills().then(data => { setSkills(data.skills || []); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  const doSearch = async () => {
    if (!query.trim()) { setResults([]); return; }
    setResults(await searchSkills(query));
  };

  const display = results.length ? results : skills;

  return (
    <div className="panel">
      <div className="card">
        <h2>Skills</h2>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search skills..." />
          <button onClick={doSearch}>Search</button>
        </div>
        {loading ? <p className="loading">Loading...</p> :
          <div className="skills-grid">
            {display.map((s, i) => (
              <div key={i} className="skill-card">
                <div className="skill-header">
                  <strong>{s.name}</strong>
                  {s.score && <span className="badge">{s.score.toFixed(2)}</span>}
                </div>
                <div className="skill-category">{s.category}</div>
                <div className="skill-desc">{s.description?.slice(0, 150)}</div>
              </div>
            ))}
          </div>}
      </div>
    </div>
  );
}

// ── Search ──

function SearchPanel({ setSelectedMemory, activeProfile }: { setSelectedMemory: (m: any) => void; activeProfile?: string }) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<any[]>([]);
  const [status, setStatus] = useState('');

  const doSearch = async () => {
    if (!query.trim()) return;
    setStatus('Searching...');
    try {
      const data = await searchMemories(query, activeProfile || undefined);
      setResults(data.semantic_hits || []);
      setStatus(`${data.count} results`);
    } catch (e: any) { setStatus(`Error: ${e.message}`); }
  };

  return (
    <div className="panel">
      <div className="card">
        <h2>🔍 Search</h2>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search all memories..." />
          <button onClick={doSearch}>Search</button>
        </div>
        {status && <p className="muted">{status}</p>}
        {results.map((h, i) => (
          <div key={i} className="search-hit" style={{cursor: 'pointer'}} onClick={() => setSelectedMemory(h)}>
            <div className="hit-header">
              <strong>{h.content?.slice(0, 100)}</strong>
              <span className="badge">{h.score?.toFixed(3)}</span>
            </div>
            <span className="hit-category">{h.category}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

// ── Knowledge Graph Panel ──

function KnowledgeGraphPanel({ setSelectedMemory, activeProfile }: { setSelectedMemory: (m: any) => void; activeProfile?: string }) {
  const [nodes, setNodes] = useState<any[]>([]);
  const [edges, setEdges] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const data = await fetchEntities(activeProfile || undefined);
        if (!mounted) return;
        setNodes(data.nodes || []);
        setEdges(data.edges || []);
      } catch (e: any) { if (mounted) setError(e.message); }
      setLoading(false);
    })();
    return () => { mounted = false; };
  }, [activeProfile]);

  const [positions, setPositions] = useState<Record<string, {x:number,y:number}>>({});
  const svgW = 700, svgH = 500;

  useEffect(() => {
    if (!nodes.length) return;
    const cx = svgW / 2, cy = svgH / 2;
    const angleStep = (2 * Math.PI) / nodes.length;
    const radius = Math.min(svgW, svgH) * 0.35;
    const init: Record<string, {x:number,y:number}> = {};
    nodes.forEach((n, i) => {
      const a = angleStep * i - Math.PI / 2;
      init[n.id || n.name || String(i)] = { x: cx + radius * Math.cos(a), y: cy + radius * Math.sin(a) };
    });
    setPositions(init);

    let frame: number;
    let running = true;
    const sim = () => {
      if (!running) return;
      setPositions(prev => {
        const next = { ...prev };
        const keys = Object.keys(next);
        if (!keys.length) return prev;
        const centerX = svgW / 2, centerY = svgH / 2;
        const repulsion = 800;
        const centerGravity = 0.01;
        const damping = 0.85;
        const vel: Record<string, {vx:number,vy:number}> = {};
        keys.forEach(k => { vel[k] = vel[k] || { vx: 0, vy: 0 }; });

        keys.forEach(i => {
          const ni = next[i];
          keys.forEach(j => {
            if (i === j) return;
            const nj = next[j];
            let dx = ni.x - nj.x, dy = ni.y - nj.y;
            if (Math.abs(dx) < 1) dx = 1;
            if (Math.abs(dy) < 1) dy = 1;
            const distSq = dx * dx + dy * dy + 1;
            const force = repulsion / distSq;
            vel[i].vx += (dx / Math.sqrt(distSq)) * force;
            vel[i].vy += (dy / Math.sqrt(distSq)) * force;
          });
          vel[i].vx += (centerX - ni.x) * centerGravity;
          vel[i].vy += (centerY - ni.y) * centerGravity;
          vel[i].vx *= damping;
          vel[i].vy *= damping;
          ni.x += vel[i].vx;
          ni.y += vel[i].vy;
          ni.x = Math.max(20, Math.min(svgW - 20, ni.x));
          ni.y = Math.max(20, Math.min(svgH - 20, ni.y));
        });
        return next;
      });
      frame = requestAnimationFrame(sim);
    };
    frame = requestAnimationFrame(sim);
    setTimeout(() => { running = false; cancelAnimationFrame(frame); }, 4000);
    return () => { running = false; cancelAnimationFrame(frame); };
  }, [nodes]);

  const handleNodeClick = (node: any) => {
    const tag = node.name || node.id;
    if (tag) {
      setSelectedMemory({ content: `Tag: ${tag}`, score: 1, category: 'knowledge_graph', layer: 2, tags: [tag] });
    }
  };

  if (loading) return <div className="card loading">Loading graph...</div>;
  if (error) return <div className="card error">⚠️ {error}</div>;

  const maxCount = Math.max(...nodes.map(n => n.count || 1), 1);

  return (
    <div className="panel">
      <div className="card">
        <h2>🕸️ Knowledge Graph</h2>
        <p className="muted">Force-directed entity graph</p>
        <div className="graph-legend">
          <span><span className="graph-legend-dot" style={{background:'var(--accent)'}} /> category</span>
          <span><span className="graph-legend-dot" style={{background:'var(--green)'}} /> tag</span>
          {activeProfile && <span className="muted">🔍 filtered: {activeProfile}</span>}
        </div>
        <div className="graph-container">
          <svg viewBox={`0 0 ${svgW} ${svgH}`} width="100%" height={svgH}>
            {edges.map((e, i) => {
              const src = positions[e.source || e.from];
              const tgt = positions[e.target || e.to];
              if (!src || !tgt) return null;
              return <line key={i} x1={src.x} y1={src.y} x2={tgt.x} y2={tgt.y} className="graph-edge" />;
            })}
            {nodes.map((n, i) => {
              const pos = positions[n.id || n.name || String(i)];
              if (!pos) return null;
              const r = Math.max(6, 20 * (n.count || 1) / maxCount);
              const isCategory = n.type === 'category';
              return (
                <g key={i} className="graph-node" onClick={() => handleNodeClick(n)} style={{cursor:'pointer'}}>
                  <circle cx={pos.x} cy={pos.y} r={r} fill={isCategory ? 'var(--accent)' : 'var(--green)'} opacity={0.8} />
                  <text x={pos.x} y={pos.y + r + 12} textAnchor="middle" className="graph-label" fill="var(--text)">
                    {n.name || n.id}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
      </div>
    </div>
  );
}

// ── Trust Scoring Panel ──

function TrustScoringPanel({ setSelectedMemory }: { setSelectedMemory: (m: any) => void }) {
  const [dist, setDist] = useState<Record<string,number>>({});
  const [total, setTotal] = useState(0);
  const [memories, setMemories] = useState<any[]>([]);
  const [filter, setFilter] = useState<'all' | 'low' | 'high'>('all');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const d = await (await fetch('/distribution')).json();
        setDist(d.buckets || {});
        setTotal(d.total || 0);
      } catch (e) {}
      try {
        const data = await (await fetch('/recall', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query:'', limit:100, min_score:0})})).json();
        const hits = data.semantic_hits || [];
        const cache = (data.hot_cache || []).map((c:string) => ({content:c, score:1, layer:1, category:'hot_cache'}));
        const all = [...hits, ...cache].sort((a:any,b:any) => (b.score||0) - (a.score||0));
        setMemories(all);
      } catch (e) {}
      setLoading(false);
    })();
  }, []);

  const avg = memories.length ? memories.reduce((s:number, m:any) => s + (m.score || 0), 0) / memories.length : 0;

  const buckets = Object.entries(dist).sort(([a],[b]) => parseFloat(a) - parseFloat(b));
  const maxBucket = Math.max(...Object.values(dist), 1);
  const barW = 500;

  const filtered = memories.filter(m => {
    const s = m.score || 0;
    if (filter === 'low') return s < 0.4;
    if (filter === 'high') return s >= 0.6;
    return true;
  });

  if (loading) return <div className="card loading">Loading trust data...</div>;

  return (
    <div className="panel">
      <div className="card">
        <h2>📊 Trust Scoring</h2>
        <p className="muted">Importance distribution across {total} memories</p>
        <div className="trust-filters">
          <button className={filter==='all'?'active':''} onClick={()=>setFilter('all')}>All</button>
          <button className={filter==='low'?'active':''} onClick={()=>setFilter('low')}>⬇ Low importance</button>
          <button className={filter==='high'?'active':''} onClick={()=>setFilter('high')}>⬆ High importance</button>
        </div>
        <div className="trust-bar-chart">
          <svg width={barW + 80} height={buckets.length * 28 + 20}>
            {buckets.map(([bucket, count], i) => {
              const barH = 20;
              const y = i * 28 + 10;
              const w = (count / maxBucket) * barW;
              return (
                <g key={bucket}>
                  <text x={0} y={y + barH - 4} className="trust-bar-label">{bucket}</text>
                  <rect x={50} y={y} width={Math.max(w, 2)} height={barH} className="trust-bar" rx={3}>
                    <title>{count} memories</title>
                  </rect>
                  <text x={50 + w + 6} y={y + barH - 4} className="trust-bar-label" style={{fontWeight:600}}>{count}</text>
                </g>
              );
            })}
          </svg>
        </div>
        <div className="stat"><span>Average importance</span><span>{(avg * 100).toFixed(1)}%</span></div>
        <div className="stat"><span>Total shown</span><span>{filtered.length}</span></div>
        <h3 style={{marginTop:'16px', fontSize:'calc(14px * var(--font-scale))', color:'var(--accent)'}}>Memory Browser</h3>
        <div className="trust-grid">
          {filtered.map((m, i) => (
            <div key={i} className="layer-item" style={{cursor:'pointer'}} onClick={() => setSelectedMemory(m)}>
              <div className="layer-item-header">
                <strong>{m.content?.slice(0, 60)}</strong>
                <span className="badge">{(m.score || 0).toFixed(2)}</span>
              </div>
              <div className="layer-item-meta">
                {m.category}{m.layer ? ` · L${m.layer}` : ''}
              </div>
              <div className="layer-item-desc">{m.content?.slice(0, 100)}</div>
              <div className="progress-bar" style={{marginTop:'6px'}}>
                <div className="progress-fill" style={{width:`${Math.min((m.score||0)*100, 100)}%`}} />
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Session Timeline Panel ──

function SessionTimelinePanel({ setSelectedMemory }: { setSelectedMemory: (m: any) => void }) {
  const [days, setDays] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      try {
        const data = await (await fetch('/sessions/timeline')).json();
        setDays(data.days || []);
      } catch (e) {}
      setLoading(false);
    })();
  }, []);

  if (loading) return <div className="card loading">Loading timeline...</div>;
  if (!days.length) return <div className="card"><h2>📅 Session Timeline</h2><p className="muted">No sessions recorded yet.</p></div>;

  return (
    <div className="panel">
      <div className="card">
        <h2>📅 Session Timeline</h2>
        <p className="muted">Date-grouped session history</p>
        <div className="timeline-container">
          {days.map((day: any, di: number) => (
            <div key={di}>
              <div className="timeline-date">{day.date}</div>
              {(day.sessions || day.entries || []).map((entry: any, ei: number) => {
                const outcome = entry.outcome || entry.result || '';
                const isSuccess = outcome.toLowerCase().includes('success') || outcome.toLowerCase().includes('complete');
                const title = entry.title || entry.name || `Session ${ei + 1}`;
                return (
                  <div
                    key={ei}
                    className="timeline-entry"
                    onClick={() => setSelectedMemory({
                      content: entry.content || entry.description || title,
                      score: entry.score || 0.7,
                      layer: 4,
                      category: entry.category || 'episodic',
                      timestamp: entry.timestamp || day.date,
                      title: title,
                    })}
                    style={{cursor:'pointer'}}
                  >
                    <div className="layer-item-header">
                      <strong>{title}</strong>
                      <span className={`timeline-outcome ${isSuccess ? 'success' : ''}`}>
                        {isSuccess ? '✓' : '✗'}
                      </span>
                    </div>
                    {outcome && <div className="timeline-outcome" style={{fontSize:'calc(11px * var(--font-scale))'}}>{outcome}</div>}
                    <div className="layer-item-desc">{entry.content?.slice(0, 150) || entry.description?.slice(0, 150) || ''}</div>
                    {entry.decisions && entry.decisions.length > 0 && (
                      <div className="timeline-decisions">
                        <span className="muted">Decisions:</span>
                        <ul>
                          {entry.decisions.slice(0, 5).map((d: string, i: number) => <li key={i}>{d}</li>)}
                        </ul>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ── Memory Detail Modal ──

function MemoryDetailModal({ memory, onClose, onForget }: { memory: any; onClose: () => void; onForget: (id: string) => void }) {
  const [curMemory, setCurMemory] = useState(memory);
  useEffect(() => { setCurMemory(memory); }, [memory]);
  const mem = curMemory || memory;
  if (!mem) return null;
  const memId = mem.memory_id || mem.id || '—';
  const truncatedId = memId.length > 16 ? memId.slice(0, 8) + '...' + memId.slice(-4) : memId;
  const importance = typeof mem.importance === 'number' ? mem.importance : (mem.score && mem.score < 1 ? mem.score : 0.7);
  const tags = mem.tags ? (typeof mem.tags === 'string' ? mem.tags.split(',').map((t: string) => t.trim()) : mem.tags) : [];
  const timestamp = mem.timestamp || mem.created_at || null;

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal-card" onClick={e => e.stopPropagation()}>
        <button className="modal-close" onClick={onClose}>✕</button>
        <h2 style={{marginBottom:'12px', paddingRight:'30px'}}>Memory Detail</h2>

        <div className="modal-section">
          <strong>Content</strong>
          <p style={{color:'var(--text)', lineHeight:1.5, fontSize:'calc(13px * var(--font-scale))', whiteSpace:'pre-wrap'}}>
            {mem.content || '—'}
          </p>
        </div>

        {mem.layer !== undefined && (
          <div className="modal-section">
            <strong>Layer</strong>
            <span>L{mem.layer}</span>
          </div>
        )}

        {mem.category && (
          <div className="modal-section">
            <strong>Category</strong>
            <span>{mem.category}</span>
          </div>
        )}

        <div className="modal-section">
          <strong>Importance</strong>
          <div style={{display:'flex', alignItems:'center', gap:'8px', width:'100%'}}>
            <div className="progress-bar">
              <div className="progress-fill" style={{width:`${Math.min(importance * 100, 100)}%`}} />
            </div>
            <span style={{color:'var(--text)', fontWeight:600, fontSize:'calc(12px * var(--font-scale))', flexShrink:0}}>
              {(importance * 100).toFixed(0)}%
            </span>
          </div>
        </div>

        {mem.score !== undefined && (
          <div className="modal-section">
            <strong>Score</strong>
            <span>{mem.score.toFixed(4)}</span>
          </div>
        )}

        <div className="modal-section">
          <strong>Memory ID</strong>
          <span className="path">{truncatedId}</span>
        </div>

        {timestamp && (
          <div className="modal-section">
            <strong>Timestamp</strong>
            <span>{new Date(timestamp).toLocaleString()}</span>
          </div>
        )}

        {tags.length > 0 && (
          <div className="modal-section">
            <strong>Tags</strong>
            <div className="layer-item-tags">
              {tags.map((t: string) => <span key={t} className="tag">{t}</span>)}
            </div>
          </div>
        )}

        <RelatedMemoriesSection memoryId={memId} onSelect={(m) => {
          setCurMemory({ ...m, memory_id: m.memory_id || m.id || m._id });
        }} />

        <div style={{marginTop:'16px', display:'flex', gap:'8px'}}>
          <button
            style={{
              padding:'calc(8px * var(--font-scale)) calc(16px * var(--font-scale))',
              background:'#f85149', color:'#fff', border:'none',
              borderRadius:'calc(4px * var(--font-scale))', cursor:'pointer',
              fontWeight:600, fontSize:'inherit',
            }}
            onClick={() => onForget(memId)}
          >
            🗑 Forget
          </button>
          <button
            style={{
              padding:'calc(8px * var(--font-scale)) calc(16px * var(--font-scale))',
              background:'var(--surface)', color:'var(--text)', border:'1px solid var(--border)',
              borderRadius:'calc(4px * var(--font-scale))', cursor:'pointer',
              fontSize:'inherit',
            }}
            onClick={onClose}
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

// ── Related Memories Section ──

function RelatedMemoriesSection({ memoryId, onSelect }: { memoryId: string; onSelect: (m: any) => void }) {
  const [related, setRelated] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!memoryId || memoryId === '—') return;
    let mounted = true;
    setLoading(true);
    (async () => {
      try {
        const data = await (await fetch(`/related/${memoryId}`)).json();
        if (mounted) setRelated((data.related || []).slice(0, 5));
      } catch (e) {}
      if (mounted) setLoading(false);
    })();
    return () => { mounted = false; };
  }, [memoryId]);

  if (!related.length) return null;

  return (
    <div className="related-section">
      <strong style={{color:'var(--muted)', fontSize:'calc(12px * var(--font-scale))', display:'block', marginBottom:'8px'}}>
        Related Memories {loading ? '(loading...)' : `(${related.length})`}
      </strong>
      {loading ? (
        <p className="muted">Loading...</p>
      ) : (
        <div className="related-grid" style={{display:'flex', flexDirection:'column', gap:'6px'}}>
          {related.map((r, i) => (
            <div key={i} className="related-card" onClick={() => onSelect(r)} style={{cursor:'pointer'}}>
              <div className="layer-item-header">
                <strong>{r.content?.slice(0, 60)}{r.content?.length > 60 ? '...' : ''}</strong>
                <span className="badge">{(r.score || 0).toFixed(2)}</span>
              </div>
              <div className="layer-item-meta">{r.category || 'general'}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Profile Panel ──

function ProfilePanel({ setSelectedMemory }: { setSelectedMemory: (m: any) => void }) {
  const [query, setQuery] = useState('user Jeremy profile');
  const [results, setResults] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');

  const doSearch = async () => {
    if (!query.trim()) return;
    setLoading(true);
    setStatus('Querying Engram...');
    try {
      const data = await searchMemoriesFull(query, 20, 0.2);
      setResults(data);
      setStatus(`${data.length} results`);
    } catch (e: any) { setStatus(`Error: ${e.message}`); }
    setLoading(false);
  };

  return (
    <div className="panel">
      <div className="card">
        <h2>👤 Profile</h2>
        <p className="muted">User-related memories from Engram</p>
        <div className="search-bar">
          <input value={query} onChange={e => setQuery(e.target.value)} onKeyDown={e => e.key === 'Enter' && doSearch()}
            placeholder="Search user memories..." />
          <button onClick={doSearch}>Search</button>
        </div>
        <button className="profile-refresh" onClick={doSearch} disabled={loading}>
          {loading ? 'Searching...' : '🔄 Refresh profile'}
        </button>
        {status && <p className="muted" style={{marginTop:'8px'}}>{status}</p>}
        {results.length > 0 && (
          <div className="profile-grid">
            {results.map((r, i) => (
              <div key={i} className="layer-item" style={{cursor:'pointer'}} onClick={() => setSelectedMemory(r)}>
                <div className="layer-item-header">
                  <strong>{r.content?.slice(0, 80)}</strong>
                  {r.score && <span className="badge">{r.score.toFixed(2)}</span>}
                </div>
                <div className="layer-item-meta">
                  {r.category}{r.layer ? ` · L${r.layer}` : ''}
                </div>
                <div className="layer-item-desc">{r.content?.slice(0, 150)}</div>
              </div>
            ))}
          </div>
        )}
        {!loading && results.length === 0 && status && <p className="muted" style={{marginTop:'8px'}}>No user-related memories found.</p>}
      </div>
    </div>
  );
}

// ── Synthesize Panel ──

function SynthesizePanel() {
  const [query, setQuery] = useState('');
  const [synthesis, setSynthesis] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('');

  const doSynthesize = async () => {
    if (!query.trim()) return;
    setLoading(true);
    setStatus('Running synthesis...');
    try {
      const data = await searchMemoriesFull(query, 5, 0.3);
      setSynthesis(data);
      setStatus(`Top ${data.length} results`);
    } catch (e: any) { setStatus(`Error: ${e.message}`); }
    setLoading(false);
  };

  return (
    <div className="panel">
      <div className="card">
        <h2>🧠 Synthesize</h2>
        <p className="muted">Cross-layer memory synthesis</p>
        <div className="synthesize-panel">
          <textarea
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Enter a query to synthesize memories..."
            rows={4}
          />
          <button onClick={doSynthesize} disabled={loading}>
            {loading ? 'Processing...' : '⚡ Run Synthesis'}
          </button>
        </div>
        {status && <p className="muted">{status}</p>}
        {synthesis.length > 0 && (
          <div className="synth-results">
            <h3 style={{color:'var(--accent)', fontSize:'calc(14px * var(--font-scale))', marginBottom:'8px', marginTop:'12px'}}>
              Synthesis for: "{query}"
            </h3>
            {synthesis.map((r, i) => (
              <div key={i} className="synth-result">
                <div className="synth-result-header">
                  <span className="synth-result-num">#{i + 1}</span>
                  <span className="badge">{(r.score || 0).toFixed(3)}</span>
                  {r.layer && <span className="badge" style={{background:'var(--orange)', color:'#000'}}>L{r.layer}</span>}
                  {r.category && <span className="badge" style={{background:'var(--green)', color:'#000'}}>{r.category}</span>}
                </div>
                <div className="synth-result-content">{r.content}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ── How It Works ──

function HowPanel() {
  return (
    <div className="panel">
      <div className="card how-page">
        <h2>🧠 How Engram Works</h2>
        <p className="muted">A 5-layer memory system for Hermes Agent — serving as the sole source of truth for skills and memories. Runs as a Docker container with MCP server and Hermes memory provider plugin.</p>

        <div className="how-flow">
          <div className="flow-step">
            <div className="flow-num">1</div>
            <div className="flow-body">
              <strong>Layer 1: Hot Cache</strong>
              <p>In-memory, persisted to disk. Auto-populated from every write and every recall top hit. Last 30 items kept, last 15 returned. Survives restarts via JSON dump/load.</p>
            </div>
          </div>
          <div className="flow-arrow">{'\u2193'}</div>
          <div className="flow-step">
            <div className="flow-num">2</div>
            <div className="flow-body">
              <strong>Layer 2: Semantic Index</strong>
              <p>ChromaDB (all-MiniLM-L6-v2, 384-dim). All new memories land here. <strong>Dedup-on-write:</strong> content with score &ge; 0.85 merges instead of duplicating (returns existing ID, boosts importance). <strong>Junk detection:</strong> bare headers, test debris, keymash strings, loading-bar artifacts all rejected before ChromaDB.</p>
            </div>
          </div>
          <div className="flow-arrow">{'\u2193'}</div>
          <div className="flow-step">
            <div className="flow-num">3</div>
            <div className="flow-body">
              <strong>Layer 3: Procedural</strong>
              <p><em>Auto-promoted from L2:</em> memories recalled &ge; 2 times with importance &ge; 0.40 become workflows/procedures. Category prefix convention: <code>skill</code> &rarr; <code>procedural_skill</code>.</p>
            </div>
          </div>
          <div className="flow-arrow">{'\u2193'}</div>
          <div className="flow-step">
            <div className="flow-num">4</div>
            <div className="flow-body">
              <strong>Layer 4: Episodic</strong>
              <p><em>Auto-promoted from L3:</em> memories recalled &ge; 4 times with importance &ge; 0.55 become session patterns with timestamps, tags, and outcomes.</p>
            </div>
          </div>
          <div className="flow-arrow">{'\u2193'}</div>
          <div className="flow-step">
            <div className="flow-num">5</div>
            <div className="flow-body">
              <strong>Layer 5: Reflective</strong>
              <p><em>Auto-promoted from L4:</em> memories recalled &ge; 8 times with importance &ge; 0.70 become hardened insights with topics, actions, and success scores.</p>
            </div>
          </div>
        </div>

        <h3>{'\u2699\uFE0F'} Automation Pipeline (no cron)</h3>
        <div className="how-section">
          <div className="how-steps">
            <div className="how-step"><span>1</span> <strong>Dedup-on-write:</strong> Every store checks semantic similarity at 0.85. Duplicate merges importance, returns existing ID. Skills index also uses SHA256 content-hash dedup within a batch. No duplicate cruft.</div>
            <div className="how-step"><span>2</span> <strong>Junk detection:</strong> Inline <code>_is_junk()</code> rule rejects bare markdown headers, test debris, keymash strings, and loading-bar artifacts. Auto-cleanup runs every 3 hours during consolidation.</div>
            <div className="how-step"><span>3</span> <strong>Auto-consolidation:</strong> Daemon thread every 30 min. Decays memories older than 30 days. Purges entries below 0.05 importance. Zero cron dependency.</div>
            <div className="how-step"><span>4</span> <strong>Layer promotion:</strong> Frequently-recalled L2 memories auto-graduate: L2&rarr;L3 (2 recalls + 0.40 imp), L3&rarr;L4 (4 + 0.55), L4&rarr;L5 (8 + 0.70). Access counts incremented on every recall.</div>
            <div className="how-step"><span>5</span> <strong>L1 persistence:</strong> Hot cache auto-saved to <code>l1_hot_cache.json</code> on graceful shutdown, reloaded on restart. Self-pruning keeps last 30 items.</div>
            <div className="how-step"><span>6</span> <strong>Unified recall:</strong> One POST /recall searches all 5 layers simultaneously. Ranked by <code>combined_score = semantic &times; 0.6 + importance &times; 0.4</code>.</div>
          </div>
        </div>

        <h3>{'🔄'} How Hermes Uses Engram</h3>
        <div className="how-section">
          <div className="how-steps">
            <div className="how-step"><span>A</span> <strong>Memory Provider Plugin:</strong> Engram provides a Hermes plugin at <code>$HERMES_HOME/plugins/engram/</code> that auto-prefetches context every turn. The plugin calls <code>POST /recall</code> and <code>POST /remember</code> via stdlib <code>urllib</code> &mdash; no external HTTP library needed.</div>
            <div className="how-step"><span>B</span> <strong>Every turn, first:</strong> Query <code>POST /skills/search</code> for skills (score &gt; 0.4) and <code>POST /recall</code> for memories (min 0.3). Engram is the primary source of truth. The system prompt block you see above is injected automatically.</div>
            <div className="how-step"><span>C</span> <strong>Fallback only:</strong> If Engram is unreachable, fall back to traditional skill list and SQLite memory tool. Engram-first, Hermes-memory-second.</div>
            <div className="how-step"><span>D</span> <strong>Store everything:</strong> Every new fact &rarr; both Engram <code>POST /remember</code> (full detail) and Hermes memory tool (compact). Dual-write prevents data loss.</div>
            <div className="how-step"><span>E</span> <strong>Session complete:</strong> At end of session, call <code>POST /sessions/complete</code> &rarr; auto-stored as L4 episodic memory. Builds timeline.</div>
            <div className="how-step"><span>F</span> <strong>MCP tools:</strong> Hermes profiles can connect to Engram's MCP server for direct tool access &mdash; 8 tools including recall, remember, skill search, and health check.</div>
          </div>
        </div>

        <h3>{'📦'} Deployment: Docker (recommended)</h3>
        <div className="how-section">
          <p>Engram runs as a Docker container built through GitLab CI and pushed to GHCR:</p>
          <div className="how-steps">
            <div className="how-step"><span>1</span> <strong>3-stage Dockerfile:</strong> <code>python-builder</code> (Python deps: chromadb, sentence-transformers, mcp), <code>dashboard-builder</code> (npm deps, builds React SPA), <code>runtime</code> (only built artifacts, ~250MB final)</div>
            <div className="how-step"><span>2</span> <strong>Persistent volume:</strong> <code>engram_data:/data/engram</code> Docker volume stores ChromaDB data. Survives container rebuilds and updates.</div>
            <div className="how-step"><span>3</span> <strong>Ports:</strong> <code>0.0.0.0:8092</code> (REST API, dashboard SPA) and <code>0.0.0.0:8100</code> (MCP server). Both bound to 0.0.0.0 so memory provider plugin can reach via <code>127.0.0.1</code>.</div>
            <div className="how-step"><span>4</span> <strong>Container name:</strong> <code>engram</code>, restart policy <code>unless-stopped</code>. Entrypoint: <code>python -m engram.server_daemon</code> (not <code>server.py</code> which lacks <code>__main__</code>).</div>
            <div className="how-step"><span>5</span> <strong>Deploy script:</strong> <code>~/.hermes/scripts/engram_deploy.sh</code> polls GitLab every 3 minutes via Hermes cron. Detects new commits, pulls from GHCR, stops old container, starts new one. Preserves volume data.</div>
          </div>
          <pre className="code-block">{'docker run -d --name engram \\\n  --restart unless-stopped \\\n  -p 0.0.0.0:8092:8092 -p 0.0.0.0:8100:8100 \\\n  -v engram_data:/data/engram \\\n  ghcr.io/weistekeng/engram:latest'}</pre>
        </div>

        <h3>{'🤖'} MCP Server (port 8100)</h3>
        <div className="how-section">
          <p>Engram runs a built-in MCP server that exposes 8 tools to any Hermes profile:</p>
          <table className="how-table">
            <thead><tr><th>MCP Tool</th><th>Engram Endpoint</th><th>Description</th></tr></thead>
            <tbody>
              <tr><td><code>mcp_engram_health</code></td><td><code>GET /health</code></td><td>Health check + per-layer counts</td></tr>
              <tr><td><code>mcp_engram_recall</code></td><td><code>POST /recall</code></td><td>Cross-layer memory recall</td></tr>
              <tr><td><code>mcp_engram_remember</code></td><td><code>POST /remember</code></td><td>Store memory with auto-dedup</td></tr>
              <tr><td><code>mcp_engram_search_skills</code></td><td><code>POST /skills/search</code></td><td>Semantic skill discovery</td></tr>
              <tr><td><code>mcp_engram_index_skills</code></td><td><code>POST /skills/index</code></td><td>Re-index all skills</td></tr>
              <tr><td><code>mcp_engram_store_procedure</code></td><td><code>POST /procedures/remember</code></td><td>Store L3 procedure</td></tr>
              <tr><td><code>mcp_engram_store_episode</code></td><td><code>POST /episodes/remember</code></td><td>Store L4 episode</td></tr>
              <tr><td><code>mcp_engram_reflect</code></td><td><code>POST /reflect</code></td><td>Store L5 reflection</td></tr>
            </tbody>
          </table>
          <p>Configure in <code>config.yaml</code>:</p>
          <pre className="code-block">{'mcp_servers:\n  engram:\n    url: "http://127.0.0.1:8100/mcp"\n    timeout: 30\n    connect_timeout: 10'}</pre>
        </div>

        <h3>{'📡'} Memory Provider Plugin</h3>
        <div className="how-section">
          <p>Engram ships a Hermes memory provider plugin at <code>$HERMES_HOME/plugins/engram/</code>. Configured as <code>memory.provider: engram</code>:</p>
          <div className="how-steps">
            <div className="how-step"><span>{'🔑'}</span> <strong>Auto-prefetch:</strong> Every Hermes turn starts by calling <code>POST /recall</code> on <code>127.0.0.1:8092</code>. Results appear as the system prompt memory block at the top of each message.</div>
            <div className="how-step"><span>{'📝'}</span> <strong>Write mirror:</strong> When Hermes writes to its own memory tool, the plugin mirrors to <code>POST /remember</code> on Engram. Dual-write guarantees no data loss.</div>
            <div className="how-step"><span>{'📊'}</span> <strong>Session sync:</strong> On session end, <code>POST /sessions/complete</code> feeds a summary into L4 episodic memory automatically.</div>
            <div className="how-step"><span>{'\u2699\uFE0F'}</span> <strong>Health check:</strong> Plugin polls <code>GET /health</code> to verify Engram is reachable before every operation.</div>
          </div>
        </div>

        <h3>{'📊'} Metrics</h3>
        <div className="how-section">
          <p>Every recall query auto-logs to the metrics system on the Overview tab: hit rate, avg score, median, range, categories, recent query log. Metrics also track remember counts, skill search/ index operations, layer operations, and endpoint activity.</p>
        </div>

        <h3>{'💾'} Storage</h3>
        <div className="how-section">
          <table className="how-table">
            <thead><tr><th>Component</th><th>Tech</th><th>Details</th></tr></thead>
            <tbody>
              <tr><td>Vector DB</td><td>ChromaDB</td><td>Embedded, no server. all-MiniLM-L6-v2, 384-dim</td></tr>
              <tr><td>Server</td><td>Python stdlib + Uvicorn</td><td>http.server for REST, Uvicorn (MCP)</td></tr>
              <tr><td>Dashboard</td><td>React + Vite + TS</td><td>Mobile-first, font-toggle, 15 tabs</td></tr>
              <tr><td>Persistence (Docker)</td><td>Docker Volume</td><td><code>engram_data:/data/engram</code> — survives container rebuilds</td></tr>
            </tbody>
          </table>
        </div>

        <h3>{'🌐'} CI/CD Pipeline</h3>
        <div className="how-section">
          <div className="how-steps">
            <div className="how-step"><span>1</span> Push to <code>main</code> triggers GitLab CI (<code>.gitlab-ci.yml</code>): Build &rarr; Push to GHCR &rarr; Manual version tag</div>
            <div className="how-step"><span>2</span> Build uses Docker-in-Docker with host socket (no port conflicts). Multi-stage: Python deps + React SPA build</div>
            <div className="how-step"><span>3</span> Deploy cron polls every 3 minutes, detects new commits, pulls new image, swaps container with zero ChromaDB data loss</div>
          </div>
        </div>

        <h3>{'🔌'} API Reference</h3>
        <div className="how-section">
          <table className="how-table">
            <thead><tr><th>Method</th><th>Path</th><th>Layer</th><th>Description</th></tr></thead>
            <tbody>
              <tr><td>GET</td><td>/health</td><td>-</td><td>Alive check + per-layer counts, dedup/junk stats, uptime</td></tr>
              <tr><td>GET</td><td>/stats</td><td>-</td><td>Full memory stats (count, categories, embedding model, dimensions)</td></tr>
              <tr><td>GET</td><td>/metrics</td><td>-</td><td>Expanded metrics — recall, remember, skill search/index, layer ops, endpoints, errors, request_rate_1m</td></tr>
              <tr><td>GET</td><td>/layers</td><td>-</td><td>All available layers with counts</td></tr>
              <tr><td>GET</td><td>/distribution</td><td>-</td><td>Category distribution across all layers</td></tr>
              <tr><td>GET</td><td>/entities</td><td>-</td><td>Named entities extracted from memories</td></tr>
              <tr><td>GET</td><td>/sessions/timeline</td><td>4</td><td>Session timeline by day</td></tr>
              <tr><td>GET</td><td>{'/related/{id}'}</td><td>2</td><td>Semantically related memories to a given ID</td></tr>
              <tr><td>GET</td><td>{'/memory/{id}'}</td><td>2</td><td>Fetch single memory with full metadata</td></tr>
              <tr><td>GET</td><td>/export</td><td>-</td><td>Export all memories as JSON (backup/round-trip)</td></tr>
              <tr><td>GET</td><td>/dashboard</td><td>-</td><td>React SPA with 15 tabs</td></tr>
              <tr><td>POST</td><td>/remember</td><td>2</td><td>Store memory (auto-dedup + junk detection)</td></tr>
              <tr><td>POST</td><td>/recall</td><td>1-5</td><td>Unified cross-layer semantic search</td></tr>
              <tr><td>POST</td><td>/forget</td><td>2</td><td>Delete memory by ID</td></tr>
              <tr><td>POST</td><td>/consolidate</td><td>-</td><td>Manual consolidation + promotion + junk cleanup</td></tr>
              <tr><td>POST</td><td>/sessions/complete</td><td>4</td><td>Hermes session auto-feed (idempotent via session_id)</td></tr>
              <tr><td>POST</td><td>/skills/index</td><td>2</td><td>Index SKILL.md files (SHA256 content-hash dedup)</td></tr>
              <tr><td>POST</td><td>/skills/search</td><td>2</td><td>Semantic skill search</td></tr>
              <tr><td>POST</td><td>/skills/list</td><td>2</td><td>List all indexed skills</td></tr>
              <tr><td>POST</td><td>/procedures/remember</td><td>3</td><td>Store a procedure</td></tr>
              <tr><td>POST</td><td>/procedures/search</td><td>3</td><td>Search procedures</td></tr>
              <tr><td>POST</td><td>/procedures/list</td><td>3</td><td>List all procedures</td></tr>
              <tr><td>POST</td><td>/episodes/remember</td><td>4</td><td>Store an episode with tags, outcome</td></tr>
              <tr><td>POST</td><td>/episodes/search</td><td>4</td><td>Search episodes</td></tr>
              <tr><td>POST</td><td>/episodes/list</td><td>4</td><td>List all episodes with metadata</td></tr>
              <tr><td>POST</td><td>/reflect</td><td>5</td><td>Store a reflection</td></tr>
              <tr><td>POST</td><td>/reflections/search</td><td>5</td><td>Search reflections</td></tr>
              <tr><td>POST</td><td>/reflections/list</td><td>5</td><td>List all reflections</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// ── Metrics ──

function MetricsPanel() {
  const [metrics, setMetrics] = useState<any>(null);
  const [error, setError] = useState('');

  const refresh = useCallback(async () => {
    try {
      const m = await fetchMetrics();
      setMetrics(m); setError('');
    } catch (e: any) { setError(e.message); }
  }, []);

  useEffect(() => { refresh(); const i = setInterval(refresh, 15000); return () => clearInterval(i); }, [refresh]);

  if (error) return <div className="card error">⚠️ {error}</div>;
  if (!metrics) return <div className="card loading">Loading...</div>;

  const recall = metrics.recall || {};
  const rem = metrics.remember || {};
  const skillSearch = metrics.skill_search || {};
  const skillIdx = metrics.skill_index || {};
  const layerOps = metrics.layer_operations || {};
  const endpoints = metrics.endpoints || {};
  const errors = metrics.errors || {};

  const endpointEntries = Object.entries(endpoints).sort(([,a]:any,[,b]:any) => b - a);
  const errorEntries = Object.entries(errors);
  const layerOpEntries = Object.entries(layerOps);

  return (
    <div className="panel">
      <div className="card">
        <h2>📊 Metrics</h2>
        <p className="muted">Auto-refresh every 15s</p>

        <div className="metrics-row" style={{marginBottom:'12px'}}>
          <span>Request rate: <strong>{metrics.request_rate_1m ?? 0}/min</strong></span>
        </div>

        <h3>🔍 Recall</h3>
        <div className="metrics-grid">
          <div className="metric-box"><div className="metric-value">{recall.total_queries ?? 0}</div><div className="metric-label">Total</div></div>
          <div className="metric-box"><div className="metric-value">{(recall.hit_rate ?? 0) * 100}%</div><div className="metric-label">Hit Rate</div></div>
          <div className="metric-box"><div className="metric-value">{recall.hits ?? 0}</div><div className="metric-label">Hits</div></div>
          <div className="metric-box"><div className="metric-value">{recall.misses ?? 0}</div><div className="metric-label">Misses</div></div>
        </div>

        <h3>💾 Remember</h3>
        <div className="metrics-grid">
          <div className="metric-box"><div className="metric-value">{rem.remember_total ?? 0}</div><div className="metric-label">Total</div></div>
          <div className="metric-box"><div className="metric-value">{rem.remember_merged ?? 0}</div><div className="metric-label">Merged</div></div>
          <div className="metric-box"><div className="metric-value">{((rem.merge_rate ?? 0) * 100).toFixed(0)}%</div><div className="metric-label">Merge Rate</div></div>
        </div>

        <h3>🧠 Skill Search</h3>
        <div className="metrics-grid">
          <div className="metric-box"><div className="metric-value">{skillSearch.total_skill_searches ?? 0}</div><div className="metric-label">Searches</div></div>
          <div className="metric-box"><div className="metric-value">{(skillSearch.avg_score ?? 0).toFixed(3)}</div><div className="metric-label">Avg Score</div></div>
        </div>
        {skillSearch.recent_skill_searches?.length > 0 && (
          <div className="recent-list">
            <div className="muted">Recent searches</div>
            {skillSearch.recent_skill_searches.slice(0, 10).map((q: any, i: number) => (
              <div key={i} className="query-item">
                <span className="query-text">{q.query}</span>
                <span className="badge">{q.count} hits {'\u00b7'} {(q.top_score ?? 0).toFixed(2)}</span>
              </div>
            ))}
          </div>
        )}

        <h3>📦 Skill Index</h3>
        <div className="metrics-grid">
          <div className="metric-box"><div className="metric-value">{skillIdx.total_index_ops ?? 0}</div><div className="metric-label">Index Ops</div></div>
          <div className="metric-box"><div className="metric-value">{skillIdx.avg_indexed ?? 0}</div><div className="metric-label">Avg Indexed</div></div>
          <div className="metric-box"><div className="metric-value">{skillIdx.avg_skipped ?? 0}</div><div className="metric-label">Avg Skipped</div></div>
          <div className="metric-box"><div className="metric-value">{skillIdx.avg_duration_sec ?? 0}s</div><div className="metric-label">Avg Duration</div></div>
        </div>

        <h3>⚙️ Layer Operations</h3>
        <div className="layer-ops-grid">
          {layerOpEntries.length === 0 ? <span className="muted">None yet</span> :
            layerOpEntries.map(([op, count]: [string, any]) => (
              <div key={op} className="op-row">
                <span>{op}</span>
                <strong>{count}</strong>
              </div>
            ))
          }
        </div>

        <h3>🔌 Endpoint Activity</h3>
        <div className="endpoint-list">
          {endpointEntries.length === 0 ? <span className="muted">None yet</span> :
            endpointEntries.map(([path, count]: [string, any]) => (
              <div key={path} className="op-row">
                <span className="path">{path}</span>
                <strong>{count}</strong>
              </div>
            ))
          }
        </div>

        {errorEntries.length > 0 && (
          <>
            <h3>⚠️ Errors</h3>
            <div className="layer-ops-grid">
              {errorEntries.map(([type, count]: [string, any]) => (
                <div key={type} className="op-row error-row">
                  <span>{type}</span>
                  <strong>{count}</strong>
                </div>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
