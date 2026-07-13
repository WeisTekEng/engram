// Engram API client
const BASE = '';

interface Stats {
  semantic_index: {
    total_memories: number;
    categories: string[];
    persist_dir: string;
    embedding_model: string;
    embedding_dims: number;
  };
  hot_cache_size: number;
  budget_max_chars: number;
  persist_dir: string;
}

interface Health {
  status: string;
  layers: Record<string, string>;
  total_memories: number;
  uptime_seconds: number;
}

interface Skill {
  name: string;
  description: string;
  category: string;
  score: number;
}

interface SearchHit {
  content: string;
  score: number;
  category: string;
}

interface RecallResult {
  query: string;
  count: number;
  hot_cache: string[];
  semantic_hits: SearchHit[];
}

// ── Core ──

export async function fetchHealth(): Promise<Health> {
  const res = await fetch(`${BASE}/health`);
  return res.json();
}

export async function fetchStats(): Promise<Stats> {
  const res = await fetch(`${BASE}/stats`);
  return res.json();
}

export async function fetchLayers() {
  const res = await fetch(`${BASE}/layers`);
  return res.json();
}

// ── Layer 2: Skills ──

export async function fetchSkills(): Promise<{ skills: Skill[]; count: number }> {
  const res = await fetch(`${BASE}/skills/list`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}),
  });
  return res.json();
}

export async function searchSkills(query: string): Promise<Skill[]> {
  const res = await fetch(`${BASE}/skills/search`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit: 20 }),
  });
  const data = await res.json();
  return data.skills || [];
}

// ── Profile ──

export interface ProfileInfo {
  name: string;
  memory_count: number;
}

export async function fetchProfiles(): Promise<ProfileInfo[]> {
  const res = await fetch(`${BASE}/profiles`);
  const data = await res.json();
  return data.profiles || [];
}

export function profileCategory(name: string): string {
  return `profile_${name}`;
}

// ── Search ──

export async function searchMemories(query: string, profile?: string): Promise<RecallResult> {
  const body: any = { query, limit: 20, min_score: 0.2 };
  if (profile) body.category_filter = profileCategory(profile);
  const res = await fetch(`${BASE}/recall`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return res.json();
}

export async function recallLayer1(): Promise<string[]> {
  const res = await fetch(`${BASE}/recall`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: 'current', layers: [1] }),
  });
  const data = await res.json();
  return data.hot_cache || [];
}

export async function fetchHotCache(): Promise<{ items: string[]; total: number }> {
  const res = await fetch(`${BASE}/hot-cache`);
  return res.json();
}

// ── Metrics ──

interface MetricsData {
  recall: {
    total_queries: number;
    hit_rate: number;
    hits: number;
    misses: number;
    avg_score: number;
    min_score: number;
    max_score: number;
    median_score: number;
    category_distribution: Record<string, number>;
    recent_queries: { ts: number; query: string; count: number; top_score: number; categories: string[] }[];
  };
  remember: {
    remember_total: number;
    remember_merged: number;
    merge_rate: number;
  };
  skill_search: {
    total_skill_searches: number;
    avg_score: number;
    recent_skill_searches: { ts: number; query: string; count: number; top_score: number }[];
  };
  skill_index: {
    total_index_ops: number;
    avg_indexed: number;
    avg_skipped: number;
    avg_duration_sec: number;
    last_index?: { ts: number; count: number; skipped: number; duration_sec: number };
  };
  layer_operations: Record<string, number>;
  endpoints: Record<string, number>;
  errors: Record<string, number>;
  request_rate_1m: number;
}

export async function fetchMetrics(): Promise<MetricsData> {
  const res = await fetch(`${BASE}/metrics`);
  return res.json();
}

// ── Layer 3: Procedural ──

export async function fetchProcedures(): Promise<{ procedures: { name: string; content: string; steps?: string; domain?: string; score?: number }[]; count: number }> {
  const res = await fetch(`${BASE}/procedures/list`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  });
  return res.json();
}

export async function searchProcedures(query: string): Promise<any[]> {
  const res = await fetch(`${BASE}/procedures/search`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit: 20 }),
  });
  const data = await res.json();
  return data.procedures || [];
}

// ── Layer 4: Episodic ──

export async function fetchEpisodes(): Promise<{ episodes: { title: string; content: string; timestamp?: string; tags?: string; outcome?: string; score?: number }[]; count: number }> {
  const res = await fetch(`${BASE}/episodes/list`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  });
  return res.json();
}

export async function searchEpisodes(query: string): Promise<any[]> {
  const res = await fetch(`${BASE}/episodes/search`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit: 20 }),
  });
  const data = await res.json();
  return data.episodes || [];
}

// ── Layer 5: Reflective ──

export async function fetchReflections(): Promise<{ reflections: { topic: string; content: string; insight?: string; action?: string; success?: string; score?: number }[]; count: number }> {
  const res = await fetch(`${BASE}/reflections/list`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  });
  return res.json();
}

export async function searchReflections(query: string): Promise<any[]> {
  const res = await fetch(`${BASE}/reflections/search`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit: 20 }),
  });
  const data = await res.json();
  return data.reflections || [];
}

// ── Memory detail & management ──

export async function fetchMemory(id: string): Promise<any> {
  const res = await fetch(`${BASE}/memory/${id}`);
  return res.json();
}

export async function forgetMemory(id: string): Promise<{ status: string }> {
  const res = await fetch(`${BASE}/forget`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ memory_id: id }),
  });
  return res.json();
}

export async function searchMemoriesFull(query: string, limit: number = 20, min_score: number = 0.2, profile?: string): Promise<any[]> {
  const body: any = { query, limit, min_score };
  if (profile) body.category_filter = profileCategory(profile);
  const res = await fetch(`${BASE}/recall`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  const unified: any[] = [...(data.hot_cache || []).map((c: string) => ({ content: c, score: 1.0, layer: 1, category: 'hot_cache' }))];
  if (data.semantic_hits) {
    for (const hit of data.semantic_hits) {
      unified.push({ ...hit, layer: hit.layer || 2 });
    }
  }
  return unified;
}

export async function fetchDistribution(): Promise<{buckets: Record<string,number>; total:number}> {
  const res = await fetch(`${BASE}/distribution`);
  return res.json();
}

export async function fetchEntities(profile?: string): Promise<{nodes:any[]; edges:any[]}> {
  let url = `${BASE}/entities`;
  if (profile) url += `?category_filter=${encodeURIComponent(profileCategory(profile))}`;
  const res = await fetch(url);
  return res.json();
}

export async function fetchRelated(id: string): Promise<{memory_id:string; related:any[]; count:number}> {
  const res = await fetch(`${BASE}/related/${id}`);
  return res.json();
}

export async function fetchSessionTimeline(): Promise<{days:any[]}> {
  const res = await fetch(`${BASE}/sessions/timeline`);
  return res.json();
}
