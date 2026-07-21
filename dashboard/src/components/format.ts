// Pure formatting/color helpers — kept component-free for fast refresh.

// ── Layer coloring ─────────────────────────────────────────────────

export const LAYER_COLORS: Record<string, string> = {
  '1': 'var(--l1)', '2': 'var(--l2)', '3': 'var(--l3)', '4': 'var(--l4)', '5': 'var(--l5)',
};

/** Map a unified-hit layer label or category to its layer color. */
export function layerColor(layerLabel: string, category = ''): string {
  const l = layerLabel.toLowerCase();
  if (l.includes('procedural') || category.startsWith('L3_')) return 'var(--l3)';
  if (l.includes('episodic') || category.startsWith('L4_')) return 'var(--l4)';
  if (l.includes('reflection') || category.startsWith('L5_')) return 'var(--l5)';
  if (l.includes('hot')) return 'var(--l1)';
  return 'var(--l2)';
}

export function importanceColor(imp: number): string {
  if (imp >= 0.75) return 'var(--l5)';
  if (imp >= 0.5) return 'var(--teal)';
  return 'var(--faint)';
}

export function timeAgo(iso: string): string {
  if (!iso) return '';
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 90) return 'just now';
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)}d ago`;
  return new Date(iso).toLocaleDateString();
}

