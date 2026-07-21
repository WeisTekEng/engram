// Engram Knowledge Graph — types and force-directed animation
// No external dependencies — pure JS force-directed layout with tick-based animation

export interface GraphNode {
  id: string;
  label: string;
  category: string;
  layer: string;
  importance: number;
  x?: number;
  y?: number;
  vx?: number;
  vy?: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  strength: number;
}

export interface ForceState {
  nodes: GraphNode[];
  edges: GraphEdge[];
  centers: Record<string, { x: number; y: number }>;
  alpha: number;
  alphaMin: number;
  alphaDecay: number;
  width: number;
  height: number;
}

// Profile colors
const PROFILE_COLORS: Record<string, string> = {
  default: '#58a6ff',
  hermes: '#58a6ff',
  vulcan: '#ff6b6b',
  censor: '#ffd93d',
  pentester: '#6bcb77',
  sapiens: '#4d96ff',
  curio: '#ff922b',
  varitas: '#cc5de8',
};

export function profileColor(profile: string): string {
  return PROFILE_COLORS[profile] || '#8b949e';
}

export function profileLabel(profile: string): string {
  const map: Record<string, string> = {
    default: '🐚 Default',
    hermes: '🐚 Hermes',
    vulcan: '🔥 Vulcan',
    censor: '🛡️ Censor',
    pentester: '💀 Pentester',
    sapiens: '🧠 Sapiens',
    curio: '🔮 Curio',
    varitas: '⚖️ Varitas',
  };
  return map[profile] || `👤 ${profile}`;
}

/**
 * Initialize (or re-initialize) the force layout with random positions.
 * Returns a new ForceState ready for ticking.
 */
export function initForce(
  nodes: GraphNode[],
  edges: GraphEdge[],
  width: number,
  height: number,
): ForceState {
  // Compute category centers in a circle
  const categories = [...new Set(nodes.map(n => n.category))];
  const catCount = categories.length;
  const centerRadius = Math.min(width, height) * 0.3;
  const centers: Record<string, { x: number; y: number }> = {};
  categories.forEach((cat, i) => {
    const angle = (i / catCount) * Math.PI * 2 - Math.PI / 2;
    centers[cat] = {
      x: width / 2 + centerRadius * Math.cos(angle),
      y: height / 2 + centerRadius * Math.sin(angle),
    };
  });

  // Randomize all positions around a big cluster in the center
  nodes.forEach(n => {
    const spread = Math.min(width, height) * 0.35;
    const angle = Math.random() * Math.PI * 2;
    const dist = 20 + Math.random() * spread;
    n.x = width / 2 + dist * Math.cos(angle) + (Math.random() - 0.5) * 60;
    n.y = height / 2 + dist * Math.sin(angle) + (Math.random() - 0.5) * 60;
    n.vx = 0;
    n.vy = 0;
  });

  return {
    nodes,
    edges,
    centers,
    alpha: 1.0,
    alphaMin: 0.002,
    alphaDecay: 0.92,
    width,
    height,
  };
}

/**
 * Run one tick of the force simulation.
 * Returns the current alpha value. When alpha < alphaMin, the simulation has settled.
 */
export function tickForce(state: ForceState): number {
  const { nodes, edges, centers, width, height } = state;
  if (nodes.length === 0) return 0;

  const alpha = state.alpha;
  if (alpha < state.alphaMin) return alpha;

  const forces = new Map<string, { fx: number; fy: number }>();
  nodes.forEach(n => forces.set(n.id, { fx: 0, fy: 0 }));

  // 1. Category attraction
  nodes.forEach(n => {
    const center = centers[n.category];
    if (!center) return;
    const dx = center.x - (n.x || 0);
    const dy = center.y - (n.y || 0);
    const strength = 0.06 * alpha;
    const f = forces.get(n.id)!;
    f.fx += dx * strength;
    f.fy += dy * strength;
  });

  // 2. Node repulsion
  if (nodes.length < 400) {
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i];
        const b = nodes[j];
        const dx = (a.x || 0) - (b.x || 0);
        const dy = (a.y || 0) - (b.y || 0);
        const dist = Math.sqrt(dx * dx + dy * dy) || 0.1;
        const force = (400 * alpha) / (dist * dist + 1);
        const fx = (dx / dist) * force;
        const fy = (dy / dist) * force;
        forces.get(a.id)!.fx += fx;
        forces.get(a.id)!.fy += fy;
        forces.get(b.id)!.fx -= fx;
        forces.get(b.id)!.fy -= fy;
      }
    }
  }

  // 3. Edge attraction
  edges.forEach(e => {
    const src = nodes.find(n => n.id === e.source);
    const tgt = nodes.find(n => n.id === e.target);
    if (!src || !tgt) return;
    const dx = (tgt.x || 0) - (src.x || 0);
    const dy = (tgt.y || 0) - (src.y || 0);
    const strength = 0.004 * e.strength * alpha;
    const fx = dx * strength;
    const fy = dy * strength;
    forces.get(src.id)!.fx += fx;
    forces.get(src.id)!.fy += fy;
    forces.get(tgt.id)!.fx -= fx;
    forces.get(tgt.id)!.fy -= fy;
  });

  // 4. Center gravity (pull toward overall center so nothing drifts off)
  nodes.forEach(n => {
    const dx = width / 2 - (n.x || 0);
    const dy = height / 2 - (n.y || 0);
    const strength = 0.001 * alpha;
    const f = forces.get(n.id)!;
    f.fx += dx * strength;
    f.fy += dy * strength;
  });

  // Apply forces
  nodes.forEach(n => {
    const f = forces.get(n.id);
    if (!f) return;
    n.vx = ((n.vx || 0) + f.fx) * 0.45;
    n.vy = ((n.vy || 0) + f.fy) * 0.45;
    n.x = (n.x || 0) + (n.vx || 0);
    n.y = (n.y || 0) + (n.vy || 0);

    const pad = 30;
    if ((n.x || 0) < pad) n.x = pad;
    if ((n.x || 0) > width - pad) n.x = width - pad;
    if ((n.y || 0) < pad) n.y = pad;
    if ((n.y || 0) > height - pad) n.y = height - pad;
  });

  // Decay alpha
  state.alpha *= state.alphaDecay;
  return state.alpha;
}
