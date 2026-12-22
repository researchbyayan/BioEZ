import catalog from '../../shared/diagrams.json';

export interface QuizPart {
  id: string;
  label: string;
}

export interface CatalogDiagram {
  id: string;
  kind: 'model' | 'section';
  group: string;
  title: string;
  section?: string;
  keywords: string;
  organism?: string;
  hidden?: boolean;
  sectionable?: boolean;
  twin?: string;
  parts: QuizPart[];
}

export interface QuizTarget {
  id: string;
  label: string;
  prompt: string;
  acceptedIds: string[];
  bilateral: boolean;
}

export interface ClickCheckResult {
  correct: boolean;
  matchedPartId: string | null;
  clickedPartId: string;
  clickedLabel: string;
  targetId: string;
  targetLabel: string;
  acceptedIds: string[];
  misses: number;
  reveal: boolean;
}

export interface QuestionOutcome {
  targetId: string;
  label: string;
  correct: boolean;
  attempts: number;
  skipped: boolean;
  revealed: boolean;
}

export interface QuizRoundSummary {
  diagramId: string;
  diagramTitle: string;
  topic: string;
  kind: 'model' | 'section';
  correct: number;
  total: number;
  score: number;
  percent: number;
  bestStreak: number;
  outcomes: QuestionOutcome[];
}

export interface DiagramQuizResultRecord {
  id: string;
  topic: string;
  source: 'diagram_quiz';
  score: number;
  total: number;
  correct: number;
  details?: Record<string, unknown> | null;
  created: string;
}

export const MAX_MISSES_BEFORE_REVEAL = 2;
export const DEFAULT_ROUND_SIZE = 8;

const BILATERAL_GROUPED_DIAGRAMS = new Set(['human-skeleton']);

const PRIORITY_LANDMARKS: Record<string, string[]> = {
  'human-skeleton': [
    'femur',
    'humerus',
    'tibia',
    'fibula',
    'patella',
    'sternum',
    'sacrum',
    'mandible',
    'clavicle',
    'scapula',
    'radius',
    'ulna',
    'hip-bone',
    'frontal-bone',
    'occipital-bone',
    'parietal-bone',
    'temporal-bone',
    'maxilla',
    'zygomatic-bone',
    'atlas',
    'axis',
    'calcaneus',
    'costal-cartilages',
    'first-rib',
  ],
  'human-muscles': [
    'biceps-brachii',
    'triceps-brachii',
    'deltoid',
    'pectoralis-major',
    'trapezius',
    'gluteus-maximus',
    'gastrocnemius',
    'soleus',
    'sartorius',
    'biceps-femoris',
    'diaphragm',
    'sternocleidomastoid',
    'external-oblique',
    'tibialis-anterior',
    'brachioradialis',
    'serratus-anterior',
  ],
  'organ-brain': [
    'thalamus',
    'hypothalamus',
    'corpus-callosum',
    'fornix',
    'putamen',
    'olfactory-bulb',
    'optic-chiasm',
    'pineal-body',
    'substantia-nigra',
    'red-nucleus',
    'fourth-ventricle',
    'third-ventricle',
    'cerebral-aqueduct',
    'amygdaloid-complex',
    'cerebellar-vermis',
    'precentral-gyrus',
    'postcentral-gyrus',
  ],
};

const PROPER_PREFIXES = [
  'golgi',
  'haversian',
  'volkmann',
  'pacinian',
  'casparian',
  'schlemm',
  'santorini',
  'drummond',
  'lieberk',
  'heschl',
  'c1 ',
  'c2 ',
  'c3 ',
  'c4 ',
  'c5 ',
  'c6 ',
  'c7 ',
  'c8 ',
  '70s ',
  '80s ',
];

const GROUP_ORDER = [
  'Whole body',
  'Skeleton and muscles',
  'Nervous system and senses',
  'Circulatory system',
  'Respiratory system',
  'Digestive system',
  'Urinary system',
  'Immune and lymphatic system',
  'Reproductive system',
  'Skin',
  'Roots',
  'Stems',
  'Leaves',
  'Flowers and seeds',
  'Cells',
];

function slug(value: string): string {
  return value.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');
}

function stripPartPrefix(partId: string): string {
  const s = slug(partId);
  return s.startsWith('part-') ? s.slice(5) : s;
}

/** Skip non-quizzable reference meshes such as "Skeleton (for reference)" in human-muscles. */
export function isReferencePart(part: QuizPart): boolean {
  const id = (part.id || '').trim().toLowerCase();
  const label = (part.label || '').trim().toLowerCase();
  if (label.includes('(for reference)') || label.includes('for reference')) return true;
  if (id === 'skeleton' && label.includes('reference')) return true;
  return false;
}

export function getQuizzableParts(diagram: CatalogDiagram): QuizPart[] {
  const seen = new Set<string>();
  const parts: QuizPart[] = [];
  for (const part of diagram.parts || []) {
    if (!part?.id || isReferencePart(part) || seen.has(part.id)) continue;
    seen.add(part.id);
    parts.push({ id: part.id, label: part.label || part.id });
  }
  return parts;
}

export function parseBilateralPart(
  partId: string,
  label = ''
): { side: 'left' | 'right' | null; baseId: string; baseLabel: string } {
  const normId = stripPartPrefix(partId);
  const cleanLabel = label.trim();

  let side: 'left' | 'right' | null = null;
  let baseId = normId;

  const leadId = /^(left|right)-(.+)$/.exec(normId);
  if (leadId) {
    side = leadId[1] as 'left' | 'right';
    baseId = leadId[2];
  } else {
    const midId = /^(.*?)-(left|right)-(.+)$/.exec(normId);
    if (midId) {
      side = midId[2] as 'left' | 'right';
      baseId = `${midId[1]}-${midId[3]}`.replace(/^-+|-+$/g, '');
    }
  }

  let baseLabel = cleanLabel;
  if (cleanLabel) {
    const leadLabel = /^(left|right)\s+(.+)$/i.exec(cleanLabel);
    if (leadLabel) {
      side = side ?? (leadLabel[1].toLowerCase() as 'left' | 'right');
      const rest = leadLabel[2].trim();
      baseLabel = rest ? rest[0].toUpperCase() + rest.slice(1) : cleanLabel;
    } else {
      const midLabel = /^(.*?\b)(left|right)\s+(.+)$/i.exec(cleanLabel);
      if (midLabel) {
        side = side ?? (midLabel[2].toLowerCase() as 'left' | 'right');
        baseLabel = `${midLabel[1]}${midLabel[3]}`.replace(/\s{2,}/g, ' ').trim();
      }
    }
  }

  if (!baseLabel) {
    const words = baseId.replace(/-/g, ' ');
    baseLabel = words ? words[0].toUpperCase() + words.slice(1) : partId;
  }

  return { side, baseId, baseLabel };
}

export function formatClickPrompt(label: string): string {
  const text = (label || '').trim();
  if (!text) return 'Click the structure';
  const lower = text.toLowerCase();
  const keepCap =
    PROPER_PREFIXES.some(prefix => lower.startsWith(prefix)) ||
    (text.length >= 2 && text[0] === text[0].toUpperCase() && text[1] === text[1].toUpperCase() && /[A-Z]/.test(text[0]) && /[A-Z]/.test(text[1]));
  const formatted = keepCap ? text : text[0].toLowerCase() + text.slice(1);
  return `Click the ${formatted}`;
}

export function buildQuizTargets(
  diagram: CatalogDiagram,
  options?: { groupBilateral?: boolean }
): QuizTarget[] {
  const parts = getQuizzableParts(diagram);
  const shouldGroup =
    options?.groupBilateral ?? BILATERAL_GROUPED_DIAGRAMS.has(diagram.id);

  if (!shouldGroup) {
    return parts.map(part => ({
      id: part.id,
      label: part.label,
      prompt: formatClickPrompt(part.label),
      acceptedIds: [part.id],
      bilateral: false,
    }));
  }

  const sidesByBase = new Map<string, { left?: QuizPart; right?: QuizPart }>();
  const parsedById = new Map<string, ReturnType<typeof parseBilateralPart>>();

  for (const part of parts) {
    const parsed = parseBilateralPart(part.id, part.label);
    parsedById.set(part.id, parsed);
    if (parsed.side) {
      const entry = sidesByBase.get(parsed.baseId) ?? {};
      entry[parsed.side] = part;
      sidesByBase.set(parsed.baseId, entry);
    }
  }

  const targets: QuizTarget[] = [];
  const emittedBases = new Set<string>();

  for (const part of parts) {
    const parsed = parsedById.get(part.id)!;
    const pair = sidesByBase.get(parsed.baseId);
    if (parsed.side && pair?.left && pair?.right) {
      if (emittedBases.has(parsed.baseId)) continue;
      emittedBases.add(parsed.baseId);
      targets.push({
        id: parsed.baseId,
        label: parsed.baseLabel,
        prompt: formatClickPrompt(parsed.baseLabel),
        acceptedIds: [pair.left.id, pair.right.id],
        bilateral: true,
      });
    } else {
      targets.push({
        id: part.id,
        label: part.label,
        prompt: formatClickPrompt(part.label),
        acceptedIds: [part.id],
        bilateral: false,
      });
    }
  }

  return targets;
}

export const QUIZ_CATALOG: CatalogDiagram[] = (catalog as CatalogDiagram[]);

export function getQuizzableDiagrams(source: CatalogDiagram[] = QUIZ_CATALOG): CatalogDiagram[] {
  return source
    .filter(d => !d.hidden)
    .map(d => ({ ...d, parts: getQuizzableParts(d) }))
    .filter(d => d.parts.length >= 2 && buildQuizTargets(d).length >= 2);
}

export function filterDiagrams(
  diagrams: CatalogDiagram[],
  options: { query?: string; kind?: 'all' | 'model' | 'section'; organism?: string } = {}
): CatalogDiagram[] {
  const query = (options.query || '').trim().toLowerCase();
  const kind = options.kind || 'all';
  const organism = options.organism || 'All';

  return diagrams.filter(d => {
    if (kind !== 'all' && d.kind !== kind) return false;
    if (!query && organism !== 'All' && (d.organism || 'Human') !== organism) return false;
    if (query) {
      const haystack = `${d.title} ${d.group} ${d.keywords || ''} ${d.organism || ''}`.toLowerCase();
      if (!haystack.includes(query)) return false;
    }
    return true;
  });
}

export function groupDiagramsBySystem(
  diagrams: CatalogDiagram[]
): { group: string; items: CatalogDiagram[] }[] {
  const rank = (group: string) => {
    const idx = GROUP_ORDER.indexOf(group);
    return idx < 0 ? GROUP_ORDER.length : idx;
  };
  const sorted = [...diagrams].sort(
    (a, b) =>
      rank(a.group) - rank(b.group) ||
      (a.kind === 'model' ? 0 : 1) - (b.kind === 'model' ? 0 : 1) ||
      a.title.localeCompare(b.title)
  );
  const map = new Map<string, CatalogDiagram[]>();
  for (const item of sorted) {
    const list = map.get(item.group) ?? [];
    list.push(item);
    map.set(item.group, list);
  }
  return Array.from(map.entries()).map(([group, items]) => ({ group, items }));
}

function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function shuffle<T>(items: T[], rng: () => number): T[] {
  const copy = [...items];
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [copy[i], copy[j]] = [copy[j], copy[i]];
  }
  return copy;
}

export function buildQuizRound(
  diagram: CatalogDiagram,
  options: { count?: number; seed?: number; allParts?: boolean; groupBilateral?: boolean } = {}
): QuizTarget[] {
  const targets = buildQuizTargets(diagram, { groupBilateral: options.groupBilateral });
  if (!targets.length) return [];
  const count = Math.max(1, Math.min(options.count ?? DEFAULT_ROUND_SIZE, targets.length));
  const rng = options.seed !== undefined ? mulberry32(options.seed) : Math.random;

  const landmarks = PRIORITY_LANDMARKS[diagram.id];
  if (landmarks && !options.allParts) {
    const prioritySet = new Set(landmarks);
    const primary = shuffle(targets.filter(t => prioritySet.has(t.id)), rng);
    const secondary = shuffle(targets.filter(t => !prioritySet.has(t.id)), rng);
    return [...primary, ...secondary].slice(0, count);
  }
  return shuffle(targets, rng).slice(0, count);
}

function resolveTarget(
  diagram: CatalogDiagram,
  target: QuizTarget | string
): { id: string; label: string; acceptedIds: string[]; side: 'left' | 'right' | null } {
  const parts = getQuizzableParts(diagram);
  if (typeof target !== 'string') {
    const side = target.bilateral ? null : parseBilateralPart(target.id, target.label).side;
    return {
      id: target.id,
      label: target.label,
      acceptedIds: target.acceptedIds.length ? target.acceptedIds : [target.id],
      side,
    };
  }

  const exact = parts.find(p => p.id === target || stripPartPrefix(p.id) === stripPartPrefix(target));
  if (exact) {
    return {
      id: exact.id,
      label: exact.label,
      acceptedIds: [exact.id],
      side: parseBilateralPart(exact.id, exact.label).side,
    };
  }

  const normTarget = stripPartPrefix(target);
  const parsedTarget = parseBilateralPart(target, target);
  const matched = parts.filter(p => {
    const parsed = parseBilateralPart(p.id, p.label);
    const labelSlug = slug(p.label);
    const baseLabelSlug = slug(parsed.baseLabel);
    if (parsedTarget.side) {
      return parsed.side === parsedTarget.side && (parsed.baseId === parsedTarget.baseId || baseLabelSlug === parsedTarget.baseId);
    }
    return parsed.baseId === normTarget || baseLabelSlug === normTarget || labelSlug === normTarget;
  });

  if (matched.length === 1) {
    return {
      id: matched[0].id,
      label: matched[0].label,
      acceptedIds: [matched[0].id],
      side: parseBilateralPart(matched[0].id, matched[0].label).side,
    };
  }
  if (matched.length > 1) {
    const parsed = parseBilateralPart(matched[0].id, matched[0].label);
    return {
      id: parsed.baseId,
      label: parsed.baseLabel,
      acceptedIds: matched.map(p => p.id),
      side: null,
    };
  }

  return {
    id: target,
    label: parsedTarget.baseLabel,
    acceptedIds: [target],
    side: parsedTarget.side,
  };
}

export function checkPartClick(
  diagram: CatalogDiagram,
  target: QuizTarget | string,
  clickedPartId: string,
  hitPartIds?: string[],
  missesSoFar = 0
): ClickCheckResult {
  const resolved = resolveTarget(diagram, target);
  const allParts = new Map((diagram.parts || []).map(p => [p.id, p.label]));

  const candidates: string[] = [];
  if (clickedPartId) candidates.push(clickedPartId);
  for (const id of hitPartIds || []) {
    if (id && !candidates.includes(id)) candidates.push(id);
  }

  const acceptedSet = new Set(resolved.acceptedIds);
  const acceptedStripped = new Set(resolved.acceptedIds.map(stripPartPrefix));
  const targetBaseId = parseBilateralPart(resolved.id, resolved.label).baseId;

  let matchedPartId: string | null = null;
  for (const cand of candidates) {
    if (acceptedSet.has(cand) || acceptedStripped.has(stripPartPrefix(cand))) {
      matchedPartId = cand;
      break;
    }
    if (resolved.side === null) {
      const candLabel = allParts.get(cand) || '';
      const candBaseId = parseBilateralPart(cand, candLabel).baseId;
      if (candBaseId === targetBaseId) {
        matchedPartId = cand;
        break;
      }
    }
  }

  const correct = matchedPartId !== null;
  const misses = correct ? missesSoFar : missesSoFar + 1;
  const reveal = !correct && misses >= MAX_MISSES_BEFORE_REVEAL;

  let clickedLabel = allParts.get(clickedPartId);
  if (!clickedLabel) {
    const stripped = stripPartPrefix(clickedPartId);
    for (const [pid, lbl] of allParts) {
      if (stripPartPrefix(pid) === stripped) {
        clickedLabel = lbl;
        break;
      }
    }
  }
  if (!clickedLabel) {
    const words = clickedPartId.replace(/-/g, ' ').trim();
    clickedLabel = words ? words[0].toUpperCase() + words.slice(1) : 'Unknown structure';
  }

  return {
    correct,
    matchedPartId,
    clickedPartId,
    clickedLabel,
    targetId: resolved.id,
    targetLabel: resolved.label,
    acceptedIds: resolved.acceptedIds,
    misses,
    reveal,
  };
}

export function computeRoundSummary(
  diagram: CatalogDiagram,
  outcomes: QuestionOutcome[]
): QuizRoundSummary {
  const total = outcomes.length;
  const correct = outcomes.filter(o => o.correct).length;
  const score = total > 0 ? correct / total : 0;
  let streak = 0;
  let bestStreak = 0;
  for (const item of outcomes) {
    if (item.correct) {
      streak += 1;
      if (streak > bestStreak) bestStreak = streak;
    } else {
      streak = 0;
    }
  }
  return {
    diagramId: diagram.id,
    diagramTitle: diagram.title,
    topic: diagram.group || diagram.title,
    kind: diagram.kind,
    correct,
    total,
    score,
    percent: Math.round(score * 100),
    bestStreak,
    outcomes,
  };
}
