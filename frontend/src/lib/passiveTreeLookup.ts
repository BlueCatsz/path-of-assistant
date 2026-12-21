import { TreeLayoutData, TreeLayoutNode, getPassiveTreeLayout } from "./api";

export type PassiveNodeAction = "add" | "remove" | "allocated";
export type SectionIntent = "add" | "remove" | "keep" | "neutral";

export interface PassiveNodeHighlight {
  node: TreeLayoutNode;
  nodes: TreeLayoutNode[];
  action: PassiveNodeAction;
  pinned?: boolean;
}

export interface PassiveNodeLookup {
  layout: TreeLayoutData;
  nodeMap: Map<string, TreeLayoutNode>;
  adj: Map<string, string[]>;
  byLowerName: Map<string, TreeLayoutNode[]>;
  regex: RegExp | null;
}

const layoutCache = new Map<string, TreeLayoutData>();
const inFlightCache = new Map<string, Promise<TreeLayoutData>>();

function cacheKey(characterClass: string, ascendancy: string, lang = "en"): string {
  return `${characterClass.trim().toLowerCase()}:${ascendancy.trim().toLowerCase()}:${lang.trim().toLowerCase()}`;
}

export function getCachedPassiveTreeLayout(
  characterClass: string,
  ascendancy: string,
  lang = "en"
): TreeLayoutData | null {
  return layoutCache.get(cacheKey(characterClass, ascendancy, lang)) ?? null;
}

export async function loadPassiveTreeLayout(
  characterClass: string,
  ascendancy: string,
  lang = "en"
): Promise<TreeLayoutData> {
  const key = cacheKey(characterClass, ascendancy, lang);
  const cached = layoutCache.get(key);
  if (cached) return cached;

  const existing = inFlightCache.get(key);
  if (existing) return existing;

  const promise = getPassiveTreeLayout(characterClass, ascendancy, lang)
    .then((data) => {
      layoutCache.set(key, data);
      inFlightCache.delete(key);
      return data;
    })
    .catch((err) => {
      inFlightCache.delete(key);
      throw err;
    });

  inFlightCache.set(key, promise);
  return promise;
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function buildPassiveNodeLookup(layout: TreeLayoutData): PassiveNodeLookup {
  const nodeMap = new Map<string, TreeLayoutNode>();
  const adj = new Map<string, string[]>();
  const byLowerName = new Map<string, TreeLayoutNode[]>();
  const uniqueNames = new Set<string>();

  for (const node of layout.nodes) {
    nodeMap.set(node.id, node);
    if (node.t === "keystone" || node.t === "notable") {
      const name = (node.n || "").trim();
      if (name.length >= 3) {
        const lower = name.toLowerCase();
        const list = byLowerName.get(lower);
        if (list) list.push(node);
        else byLowerName.set(lower, [node]);
        uniqueNames.add(name);
      }
    }
  }

  for (const [a, b] of layout.edges) {
    let listA = adj.get(a);
    if (!listA) {
      listA = [];
      adj.set(a, listA);
    }
    listA.push(b);

    let listB = adj.get(b);
    if (!listB) {
      listB = [];
      adj.set(b, listB);
    }
    listB.push(a);
  }

  let regex: RegExp | null = null;
  if (uniqueNames.size > 0) {
    const sorted = Array.from(uniqueNames).sort((a, b) => b.length - a.length);
    const pattern = sorted.map(escapeRegExp).join("|");
    regex = new RegExp(`(?<![A-Za-z0-9'])(${pattern})(?![A-Za-z0-9'])`, "gi");
  }

  return { layout, nodeMap, adj, byLowerName, regex };
}

/**
 * Multi-source BFS distances from all allocated nodes to every reachable node.
 * Computed once per build so duplicate small node names resolve to the nearest one.
 */
export function computeDistancesFromAllocated(
  adj: Map<string, string[]>,
  allocatedIds: ReadonlySet<string>
): Map<string, number> {
  const dist = new Map<string, number>();
  if (allocatedIds.size === 0) return dist;

  const queue: string[] = [];
  for (const id of allocatedIds) {
    if (adj.has(id)) {
      dist.set(id, 0);
      queue.push(id);
    }
  }

  let head = 0;
  while (head < queue.length) {
    const curr = queue[head++];
    const d = dist.get(curr)!;
    const neighbors = adj.get(curr);
    if (!neighbors) continue;
    for (const next of neighbors) {
      if (!dist.has(next)) {
        dist.set(next, d + 1);
        queue.push(next);
      }
    }
  }

  return dist;
}

// Note: explicitly exclude Turkish negative imperative "çıkarma / çıkarmayın" from REMOVE_CUE_RE
const REMOVE_CUE_RE =
  /(?:^|[^\p{L}])(remove|removing|drop|dropping|unspec|unspecing|unspeccing|refund|refunding|cut|cutting|respec(?:\s+out)?|replace|swap\s+out|instead\s+of|drop\s+points?\s+from|fazla|gereksiz|ölü\s+uç|çıkar(?!ma(?:yın|yınız)?(?:[^\p{L}]|$))[\p{L}]*|sil(?:me)?[\p{L}]*|bırak(?!ma)[\p{L}]*|iptal|kaldır(?!ma)[\p{L}]*|geri\s+al[\p{L}]*)(?=[^\p{L}]|$)/giu;

const KEEP_CUE_RE =
  /(?:^|[^\p{L}])(don['’]t\s+remove|do\s+not\s+remove|keep|leave\s+allocated|don['’]t\s+drop|dokunma[\p{L}]*|çıkarma(?:yın|yınız)?|bırakma[\p{L}]*|koru[\p{L}]*|kalsın)(?=[^\p{L}]|$)/giu;

const ADD_CUE_RE =
  /(?:^|[^\p{L}])(add|adding|take|taking|allocate|allocating|grab|grabbing|pick\s+up|spec(?:\s+into)?|path\s+to|anoint|next\s+\d*\s*(?:points?|nodes?)|önerilen|sonraki|alternatif|ekle[\p{L}]*|alabilirsin|almalısın|aç[\p{L}]*)(?=[^\p{L}]|$)/giu;

// Turkish/English landmark cues immediately following a node name (e.g. "Primal Sundering yanından", "Honed Instincts’ten", "near X")
const LANDMARK_AFTER_RE =
  /^\s*(?:['’](?:ten|tan|den|dan|te|ta|de|da|in|ın|un|ün|e|a)\b|yanından|yanında|çevresinde|tarafından|doğru|yakınında|from\b|towards?\b)/i;

function lastCueIndex(text: string, re: RegExp): number {
  re.lastIndex = 0;
  let last = -1;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    last = m.index;
  }
  return last;
}

export function classifyIntentText(text: string): SectionIntent {
  const keepIdx = lastCueIndex(text, KEEP_CUE_RE);
  const removeIdx = lastCueIndex(text, REMOVE_CUE_RE);
  const addIdx = lastCueIndex(text, ADD_CUE_RE);

  if (keepIdx >= 0 && keepIdx >= removeIdx && keepIdx >= addIdx) return "keep";
  if (removeIdx >= 0 && removeIdx >= addIdx) return "remove";
  if (addIdx >= 0) return "add";
  return "neutral";
}

export interface HeadingSection {
  offset: number;
  intent: SectionIntent;
}

export function parseHeadingSections(markdown: string): HeadingSection[] {
  const sections: HeadingSection[] = [];
  const re = /^#{1,4}\s+(.+)$/gm;
  let m: RegExpExecArray | null;
  while ((m = re.exec(markdown)) !== null) {
    sections.push({
      offset: m.index,
      intent: classifyIntentText(m[1]),
    });
  }
  return sections;
}

export function getSectionIntentAtOffset(
  sections: HeadingSection[],
  offset?: number
): SectionIntent {
  if (offset == null || sections.length === 0) return "neutral";
  let intent: SectionIntent = "neutral";
  for (const s of sections) {
    if (s.offset <= offset) intent = s.intent;
    else break;
  }
  return intent;
}

/**
 * Pick the best matching node(s) and action for a matched passive name:
 * - Respects both local text cues AND the active Markdown heading section (e.g. "### Passive Tree'den Çıkarabileceklerin").
 * - Highlights ALL allocated nodes matching a small/notable name when removing or referencing allocated duplicates.
 * - Keeps landmark notables (e.g. "Primal Sundering yanından", "Honed Instincts'ten") as gold allocated references rather than red removes.
 */
export function resolveMatchedNodeWithAction(
  lookup: PassiveNodeLookup,
  matchedText: string,
  beforeText: string,
  afterText: string,
  sectionIntent: SectionIntent,
  allocatedIds?: ReadonlySet<string>,
  allocatedDistances?: ReadonlyMap<string, number>,
  inEmphasis?: boolean
): { node: TreeLayoutNode; nodes: TreeLayoutNode[]; action: PassiveNodeAction } | null {
  const candidates = lookup.byLowerName.get(matchedText.toLowerCase());
  if (!candidates || candidates.length === 0) return null;

  const canonical = candidates[0].n;
  const isSingleWord = !canonical.includes(" ");
  const hasMajorNode = candidates.some(
    (c) => c.t === "keystone" || c.t === "notable"
  );

  if (hasMajorNode) {
    if (isSingleWord && !inEmphasis && matchedText !== canonical) {
      return null;
    }
  } else {
    // Small / Jewel nodes: keep prose clean
    if (isSingleWord) {
      if (!inEmphasis || matchedText !== canonical) return null;
    } else if (!inEmphasis && matchedText !== canonical) {
      return null;
    }
  }

  const windowBefore = beforeText.slice(-90);
  const localIntent = classifyIntentText(windowBefore);
  const effectiveIntent: SectionIntent =
    localIntent !== "neutral" ? localIntent : sectionIntent;

  const isLandmark = LANDMARK_AFTER_RE.test(afterText.slice(0, 28));

  const pool = hasMajorNode
    ? candidates.filter((c) => c.t === "keystone" || c.t === "notable")
    : candidates;

  const allocatedPool = allocatedIds
    ? pool.filter((c) => allocatedIds.has(c.id))
    : [];
  const unallocatedPool = allocatedIds
    ? pool.filter((c) => !allocatedIds.has(c.id))
    : pool;

  // 1. If we're in a remove context and the build has allocated node(s) with this name
  if (effectiveIntent === "remove" && allocatedPool.length > 0) {
    // If it's a landmark notable (e.g. "Primal Sundering yanından"), keep it gold as a reference
    if (isLandmark && hasMajorNode) {
      return {
        node: allocatedPool[0],
        nodes: allocatedPool,
        action: "allocated",
      };
    }
    return {
      node: allocatedPool[0],
      nodes: allocatedPool,
      action: "remove",
    };
  }

  // 2. If we're in a keep context (e.g. "### Çıkarma") and the build has allocated node(s)
  if (effectiveIntent === "keep" && allocatedPool.length > 0) {
    return {
      node: allocatedPool[0],
      nodes: allocatedPool,
      action: "allocated",
    };
  }

  // 3. Explicit add context -> pick nearest unallocated node
  if (effectiveIntent === "add" && unallocatedPool.length > 0) {
    const nearest = pickNearest(unallocatedPool, allocatedDistances);
    return {
      node: nearest,
      nodes: [nearest],
      action: "add",
    };
  }

  // 4. Neutral fallback: prefer allocated if it's a major node or if all matches are allocated
  if (allocatedPool.length > 0 && (hasMajorNode || unallocatedPool.length === 0)) {
    return {
      node: allocatedPool[0],
      nodes: allocatedPool,
      action: "allocated",
    };
  }

  if (unallocatedPool.length > 0) {
    const nearest = pickNearest(unallocatedPool, allocatedDistances);
    return {
      node: nearest,
      nodes: [nearest],
      action: "add",
    };
  }

  return {
    node: pool[0],
    nodes: [pool[0]],
    action: allocatedIds?.has(pool[0].id) ? "allocated" : "add",
  };
}

function pickNearest(
  nodes: TreeLayoutNode[],
  distances?: ReadonlyMap<string, number>
): TreeLayoutNode {
  if (!distances || distances.size === 0 || nodes.length <= 1) return nodes[0];
  let best = nodes[0];
  let bestDist = distances.get(best.id) ?? Infinity;
  for (let i = 1; i < nodes.length; i++) {
    const d = distances.get(nodes[i].id) ?? Infinity;
    if (d < bestDist) {
      bestDist = d;
      best = nodes[i];
    }
  }
  return best;
}

/**
 * Multi-source BFS from all currently allocated nodes to `targetId`.
 * Returns the ordered path (including the anchor allocated node at index 0 and targetId at the end)
 * and the number of new passive points required, or null if unreachable.
 */
export function findShortestPathToNode(
  adj: Map<string, string[]>,
  allocatedIds: ReadonlySet<string>,
  targetId: string
): { path: string[]; points: number } | null {
  if (allocatedIds.size === 0 || allocatedIds.has(targetId)) return null;
  if (!adj.has(targetId)) return null;

  const parent = new Map<string, string | null>();
  const queue: string[] = [];

  for (const id of allocatedIds) {
    if (adj.has(id)) {
      parent.set(id, null);
      queue.push(id);
    }
  }

  if (queue.length === 0) return null;

  let head = 0;
  let found = false;
  while (head < queue.length) {
    const curr = queue[head++];
    if (curr === targetId) {
      found = true;
      break;
    }
    const neighbors = adj.get(curr);
    if (!neighbors) continue;
    for (const next of neighbors) {
      if (!parent.has(next)) {
        parent.set(next, curr);
        if (next === targetId) {
          found = true;
          break;
        }
        queue.push(next);
      }
    }
    if (found) break;
  }

  if (!found) return null;

  const path: string[] = [];
  let cur: string | null | undefined = targetId;
  while (cur != null) {
    path.push(cur);
    cur = parent.get(cur);
  }
  path.reverse();

  return {
    path,
    points: Math.max(0, path.length - 1),
  };
}
