// Engram API client — token-aware, covers the full HTTP surface.

const BASE = '';
const TOKEN_KEY = 'engram-token';

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || '';
}
export function setToken(t: string) {
  if (t) localStorage.setItem(TOKEN_KEY, t);
  else localStorage.removeItem(TOKEN_KEY);
}

/** Set by App so any 401 anywhere opens the token dialog. */
export let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn; }

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
    ...((init?.headers as Record<string, string>) || {}),
  };
  const token = getToken();
  if (token) headers['Authorization'] = `Bearer ${token}`;
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  if (res.status === 401) {
    onUnauthorized();
    throw new Error('Unauthorized — set the API token');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `${res.status} on ${path}`);
  return data as T;
}
const get = <T,>(p: string) => req<T>(p);
const post = <T,>(p: string, body: unknown = {}) =>
  req<T>(p, { method: 'POST', body: JSON.stringify(body) });

// ── Types ──────────────────────────────────────────────────────────

export interface HealthCheck { status?: string; [k: string]: unknown }
export interface Health {
  status: string;
  checks: Record<string, HealthCheck>;
  layers: Record<string, { name: string; count: number }>;
  total_memories: number;
  uptime_seconds: number;
  dedup?: { merged_total: number };
  metrics?: { total_requests: number; errors: Record<string, number> };
}

export interface Stats {
  semantic_index: {
    total_memories: number; categories: string[]; persist_dir: string;
    embedding_model: string; embedding_dims: number;
  };
  hot_cache_size: number;
}

export interface UnifiedHit {
  memory_id: string;
  content: string;
  score: number;
  combined_score?: number;
  layer: string;
  category: string;
  importance: number;
  keyword_match?: boolean;
  metadata: Record<string, unknown>;
}

export interface RecallResponse {
  query: string; count: number;
  hot_cache: string[];
  unified: UnifiedHit[];
}

export interface RecallOptions {
  limit?: number; min_score?: number;
  layers?: number[]; scope?: string;
  since?: string; until?: string;
  include_archived?: boolean; hybrid?: boolean;
}

export interface MemoryDetail {
  id: string; content: string; category: string; importance: number;
  access_count: number; created_at: string;
  metadata: Record<string, unknown>;
}

export interface RelatedMemory { id: string; content: string; category: string; score: number }

export interface TimelineEntry {
  id: string; content: string; category: string; profile: string;
  importance: number; created_at: string;
}

export interface TrustProfile {
  name: string; count: number; avg_importance: number; max_importance: number;
  avg_recalls: number; max_recalls: number;
}

export interface GraphResponse {
  nodes: { id: string; label: string; category: string; layer: string; importance: number }[];
  edges: { source: string; target: string; strength: number }[];
  node_count: number; edge_count: number;
}

export interface MetricsData {
  recall: {
    total_queries: number; hit_rate: number; hits: number; misses: number;
    avg_score: number; median_score: number;
    category_distribution: Record<string, number>;
    recent_queries: { ts: number; query: string; count: number; top_score: number; categories: string[] }[];
  };
  remember: { remember_total: number; remember_merged: number; merge_rate: number };
  skill_search: { total_skill_searches: number; avg_score: number };
  skill_index: { total_index_ops: number; last_index?: { ts: number; count: number; skipped: number; duration_sec: number } };
  layer_operations: Record<string, number>;
  endpoints: Record<string, number>;
  errors: Record<string, number>;
  request_rate_1m: number;
}

export interface SummarizeReport {
  llm_configured: boolean;
  clusters: { category: string; episodes: number }[];
  reflections_created: number;
  episodes_archived: number;
}

// ── Calls ──────────────────────────────────────────────────────────

export const fetchHealth = () => get<Health>('/health');
export const fetchStats = () => get<Stats>('/stats');
export const fetchMetrics = () => get<MetricsData>('/metrics');
export const fetchHotCache = () => get<{ items: string[]; total: number }>('/hot-cache');
export const fetchTimeline = () => get<{ entries: TimelineEntry[]; total: number }>('/timeline');
export const fetchTrust = () => get<{ profiles: TrustProfile[]; overall_avg_importance: number; total_memories: number }>('/trust');
export const fetchGraph = () => get<GraphResponse>('/graph');
export const fetchMemory = (id: string) => get<MemoryDetail>(`/memory?id=${encodeURIComponent(id)}`);
export const fetchRelated = (id: string) => get<{ related: RelatedMemory[]; count: number }>(`/related?id=${encodeURIComponent(id)}`);

export const recall = (query: string, opts: RecallOptions = {}) =>
  post<RecallResponse>('/recall', { query, limit: 20, min_score: 0.2, ...opts });

export const remember = (body: {
  content: string; category?: string; importance?: number; scope?: string;
}) => post<{ memory_id: string; status: string; merged: boolean }>('/remember', body);

export const sendFeedback = (memory_id: string, helpful: boolean, note = '') =>
  post<{ status: string; helpful_count: number; unhelpful_count: number; importance: number; archived: boolean }>(
    '/memory/feedback', { memory_id, helpful, note });

export const supersede = (old_memory_id: string, new_content: string) =>
  post<{ status: string; memory_id: string; superseded: string }>(
    '/memory/supersede', { old_memory_id, new_content });

export const forget = (memory_id: string) =>
  post<{ status: string }>('/forget', { memory_id });

export const runConsolidate = () => post<Record<string, unknown>>('/consolidate');
export const runSummarize = (dry_run: boolean) => post<SummarizeReport>('/consolidate/summarize', { dry_run });
export const runSnapshot = () => post<{ status: string; path?: string; error?: string }>('/snapshot');
export const runSkillsIndex = () => post<Record<string, unknown>>('/skills/index');
