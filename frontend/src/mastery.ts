export type QuizSource = 'flashcard' | 'quiz' | 'diagram_quiz';

export type MasteryTier = 'just_started' | 'novice' | 'developing' | 'proficient' | 'mastered';

export type MasterySortKey = 'needs_focus' | 'highest' | 'recent' | 'name';

export interface SourceBreakdown {
  attempts: number;
  total_questions: number;
  total_correct: number;
  accuracy: number;
  mastery: number;
  tier: MasteryTier;
  tier_label: string;
  last_practiced: string | null;
}

export interface MasteryTopic {
  key: string;
  topic: string;
  mastery: number;
  weighted_accuracy: number;
  accuracy: number;
  tier: MasteryTier;
  tier_label: string;
  attempts: number;
  total_questions: number;
  total_correct: number;
  last_practiced: string | null;
  sources: Partial<Record<QuizSource, SourceBreakdown>>;
}

export interface QuizResultItem {
  id: string;
  topic: string;
  topic_key: string;
  source: QuizSource;
  score: number;
  percent: number;
  correct: number;
  total: number;
  details: Record<string, unknown> | null;
  created: string;
}

export interface MasteryOverall {
  mastery: number;
  tier: MasteryTier;
  tier_label: string;
  topics_count: number;
  mastered_count: number;
  attempts: number;
  total_questions: number;
  total_correct: number;
  accuracy: number;
  last_practiced: string | null;
}

export interface MasterySummary {
  overall: MasteryOverall;
  topics: MasteryTopic[];
  recent: QuizResultItem[];
}

export const MIN_ANSWERS_FOR_TIER = 3;

export const QUIZ_SOURCES: readonly QuizSource[] = ['flashcard', 'quiz', 'diagram_quiz'];

export const TIER_LABELS: Record<MasteryTier, string> = {
  just_started: 'Just started',
  novice: 'Novice',
  developing: 'Developing',
  proficient: 'Proficient',
  mastered: 'Mastered',
};

export const SOURCE_LABELS: Record<QuizSource, string> = {
  flashcard: 'Flashcards',
  quiz: 'Quiz',
  diagram_quiz: 'Diagram',
};

export const EMPTY_MASTERY_SUMMARY: MasterySummary = {
  overall: {
    mastery: 0,
    tier: 'just_started',
    tier_label: TIER_LABELS.just_started,
    topics_count: 0,
    mastered_count: 0,
    attempts: 0,
    total_questions: 0,
    total_correct: 0,
    accuracy: 0,
    last_practiced: null,
  },
  topics: [],
  recent: [],
};

export function normalizeTopicKey(topic: string): string {
  return topic.trim().replace(/\s+/g, ' ').toLowerCase();
}

export function isQuizSource(value: unknown): value is QuizSource {
  return value === 'flashcard' || value === 'quiz' || value === 'diagram_quiz';
}

export function isMasteryTier(value: unknown): value is MasteryTier {
  return (
    value === 'just_started' ||
    value === 'novice' ||
    value === 'developing' ||
    value === 'proficient' ||
    value === 'mastered'
  );
}

export function tierForMastery(mastery: number, totalQuestions: number): MasteryTier {
  if (!Number.isFinite(totalQuestions) || totalQuestions < MIN_ANSWERS_FOR_TIER) {
    return 'just_started';
  }
  const clamped = clampPercent(mastery);
  if (clamped >= 85) return 'mastered';
  if (clamped >= 70) return 'proficient';
  if (clamped >= 45) return 'developing';
  return 'novice';
}

export function tierLabel(tier: MasteryTier): string {
  return TIER_LABELS[tier] ?? TIER_LABELS.just_started;
}

export function sourceLabel(source: string): string {
  return isQuizSource(source) ? SOURCE_LABELS[source] : source;
}

export function clampPercent(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.round(Math.min(100, Math.max(0, value)) * 10) / 10;
}

export function formatPercent(value: number): string {
  const safe = clampPercent(value);
  return `${Math.round(safe)}%`;
}

export function formatRelativeDate(iso: string | null | undefined, nowMs: number = Date.now()): string {
  if (!iso) return 'Not yet practiced';
  const parsed = Date.parse(iso);
  if (Number.isNaN(parsed)) return 'Unknown date';
  const diffSec = Math.round((nowMs - parsed) / 1000);
  if (diffSec < 60) return 'Just now';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  if (diffDays === 1) return 'Yesterday';
  if (diffDays < 7) return `${diffDays}d ago`;
  if (diffDays < 30) {
    const weeks = Math.floor(diffDays / 7);
    return `${weeks}w ago`;
  }
  return new Date(parsed).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export function preferredPracticeSource(topic: MasteryTopic, activeFilter: QuizSource | 'all' = 'all'): QuizSource | undefined {
  if (activeFilter !== 'all') return activeFilter;
  const entries = Object.entries(topic.sources).filter(
    (entry): entry is [QuizSource, SourceBreakdown] => isQuizSource(entry[0]) && !!entry[1],
  );
  if (entries.length === 0) return undefined;
  entries.sort((a, b) => a[1].mastery - b[1].mastery || b[1].attempts - a[1].attempts);
  return entries[0][0];
}

export function sortMasteryTopics(topics: readonly MasteryTopic[], sortBy: MasterySortKey): MasteryTopic[] {
  const copy = [...topics];
  copy.sort((a, b) => {
    if (sortBy === 'highest') {
      return b.mastery - a.mastery || b.total_questions - a.total_questions || a.key.localeCompare(b.key);
    }
    if (sortBy === 'recent') {
      const aTime = a.last_practiced ? Date.parse(a.last_practiced) || 0 : 0;
      const bTime = b.last_practiced ? Date.parse(b.last_practiced) || 0 : 0;
      return bTime - aTime || a.key.localeCompare(b.key);
    }
    if (sortBy === 'name') {
      return a.topic.localeCompare(b.topic, undefined, { sensitivity: 'base' });
    }
    // 'needs_focus': lowest mastery first, then fewest answers, then name
    return a.mastery - b.mastery || a.total_questions - b.total_questions || a.key.localeCompare(b.key);
  });
  return copy;
}

export function filterMasteryBySource(summary: MasterySummary, source: QuizSource | 'all'): MasterySummary {
  if (source === 'all') return summary;

  const filteredTopics: MasteryTopic[] = [];
  for (const topic of summary.topics) {
    const breakdown = topic.sources[source];
    if (!breakdown || breakdown.attempts <= 0) continue;
    const tier = tierForMastery(breakdown.mastery, breakdown.total_questions);
    filteredTopics.push({
      key: topic.key,
      topic: topic.topic,
      mastery: clampPercent(breakdown.mastery),
      weighted_accuracy: clampPercent(breakdown.mastery),
      accuracy: clampPercent(breakdown.accuracy),
      tier,
      tier_label: tierLabel(tier),
      attempts: breakdown.attempts,
      total_questions: breakdown.total_questions,
      total_correct: breakdown.total_correct,
      last_practiced: breakdown.last_practiced,
      sources: { [source]: breakdown },
    });
  }

  const filteredRecent = summary.recent.filter((item) => item.source === source);

  if (filteredTopics.length === 0) {
    return {
      overall: { ...EMPTY_MASTERY_SUMMARY.overall },
      topics: [],
      recent: filteredRecent,
    };
  }

  const totalQuestions = filteredTopics.reduce((sum, item) => sum + item.total_questions, 0);
  const totalCorrect = filteredTopics.reduce((sum, item) => sum + item.total_correct, 0);
  const attempts = filteredTopics.reduce((sum, item) => sum + item.attempts, 0);
  const overallMastery = clampPercent(
    filteredTopics.reduce((sum, item) => sum + item.mastery, 0) / filteredTopics.length,
  );
  const overallAccuracy = totalQuestions > 0 ? clampPercent((totalCorrect / totalQuestions) * 100) : 0;
  const overallTier = tierForMastery(overallMastery, totalQuestions);
  const masteredCount = filteredTopics.filter((item) => item.tier === 'mastered').length;

  let lastPracticed: string | null = null;
  let lastMs = -Infinity;
  for (const item of filteredTopics) {
    if (!item.last_practiced) continue;
    const ms = Date.parse(item.last_practiced);
    if (!Number.isNaN(ms) && ms > lastMs) {
      lastMs = ms;
      lastPracticed = item.last_practiced;
    }
  }

  return {
    overall: {
      mastery: overallMastery,
      tier: overallTier,
      tier_label: tierLabel(overallTier),
      topics_count: filteredTopics.length,
      mastered_count: masteredCount,
      attempts,
      total_questions: totalQuestions,
      total_correct: totalCorrect,
      accuracy: overallAccuracy,
      last_practiced: lastPracticed,
    },
    topics: filteredTopics,
    recent: filteredRecent,
  };
}

export function normalizeMasterySummary(raw: unknown): MasterySummary {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return EMPTY_MASTERY_SUMMARY;
  }
  const record = raw as Record<string, unknown>;
  const rawOverall = record.overall && typeof record.overall === 'object' ? (record.overall as Record<string, unknown>) : null;
  const rawTopics = Array.isArray(record.topics) ? record.topics : [];
  const rawRecent = Array.isArray(record.recent) ? record.recent : [];

  const topics: MasteryTopic[] = [];
  for (const item of rawTopics) {
    if (!item || typeof item !== 'object') continue;
    const t = item as Record<string, unknown>;
    const topicName = typeof t.topic === 'string' ? t.topic.trim() : '';
    if (!topicName) continue;
    const totalQuestions = Math.max(0, Number(t.total_questions) || 0);
    const totalCorrect = Math.min(totalQuestions, Math.max(0, Number(t.total_correct) || 0));
    const mastery = clampPercent(Number(t.mastery) || 0);
    const tier = isMasteryTier(t.tier) ? t.tier : tierForMastery(mastery, totalQuestions);
    const sources: Partial<Record<QuizSource, SourceBreakdown>> = {};
    if (t.sources && typeof t.sources === 'object') {
      for (const [srcKey, srcVal] of Object.entries(t.sources as Record<string, unknown>)) {
        if (!isQuizSource(srcKey) || !srcVal || typeof srcVal !== 'object') continue;
        const s = srcVal as Record<string, unknown>;
        const sTotal = Math.max(0, Number(s.total_questions) || 0);
        const sMastery = clampPercent(Number(s.mastery) || 0);
        const sTier = isMasteryTier(s.tier) ? s.tier : tierForMastery(sMastery, sTotal);
        sources[srcKey] = {
          attempts: Math.max(0, Number(s.attempts) || 0),
          total_questions: sTotal,
          total_correct: Math.min(sTotal, Math.max(0, Number(s.total_correct) || 0)),
          accuracy: clampPercent(Number(s.accuracy) || 0),
          mastery: sMastery,
          tier: sTier,
          tier_label: typeof s.tier_label === 'string' ? s.tier_label : tierLabel(sTier),
          last_practiced: typeof s.last_practiced === 'string' ? s.last_practiced : null,
        };
      }
    }
    topics.push({
      key: typeof t.key === 'string' && t.key ? t.key : normalizeTopicKey(topicName),
      topic: topicName,
      mastery,
      weighted_accuracy: clampPercent(Number(t.weighted_accuracy) || mastery),
      accuracy: clampPercent(Number(t.accuracy) || 0),
      tier,
      tier_label: typeof t.tier_label === 'string' ? t.tier_label : tierLabel(tier),
      attempts: Math.max(0, Number(t.attempts) || 0),
      total_questions: totalQuestions,
      total_correct: totalCorrect,
      last_practiced: typeof t.last_practiced === 'string' ? t.last_practiced : null,
      sources,
    });
  }

  const recent: QuizResultItem[] = [];
  for (const item of rawRecent) {
    if (!item || typeof item !== 'object') continue;
    const r = item as Record<string, unknown>;
    if (typeof r.id !== 'string' || typeof r.topic !== 'string' || !isQuizSource(r.source)) continue;
    const total = Math.max(1, Number(r.total) || 1);
    const correct = Math.min(total, Math.max(0, Number(r.correct) || 0));
    const rawScore = typeof r.score === 'number' && Number.isFinite(r.score) ? r.score : correct / total;
    const score = Math.min(1, Math.max(0, rawScore));
    const rawPercent = typeof r.percent === 'number' && Number.isFinite(r.percent) ? r.percent : score * 100;
    recent.push({
      id: r.id,
      topic: r.topic,
      topic_key: typeof r.topic_key === 'string' && r.topic_key ? r.topic_key : normalizeTopicKey(r.topic),
      source: r.source,
      score,
      percent: clampPercent(rawPercent),
      correct,
      total,
      details: r.details && typeof r.details === 'object' && !Array.isArray(r.details)
        ? (r.details as Record<string, unknown>)
        : null,
      created: typeof r.created === 'string' ? r.created : '',
    });
  }

  if (!rawOverall) {
    return {
      overall: { ...EMPTY_MASTERY_SUMMARY.overall },
      topics,
      recent,
    };
  }

  const overallTotalQuestions = Math.max(0, Number(rawOverall.total_questions) || 0);
  const overallMastery = clampPercent(Number(rawOverall.mastery) || 0);
  const overallTier = isMasteryTier(rawOverall.tier)
    ? rawOverall.tier
    : tierForMastery(overallMastery, overallTotalQuestions);

  return {
    overall: {
      mastery: overallMastery,
      tier: overallTier,
      tier_label: typeof rawOverall.tier_label === 'string' ? rawOverall.tier_label : tierLabel(overallTier),
      topics_count: Math.max(0, Number(rawOverall.topics_count) || topics.length),
      mastered_count: Math.max(0, Number(rawOverall.mastered_count) || 0),
      attempts: Math.max(0, Number(rawOverall.attempts) || 0),
      total_questions: overallTotalQuestions,
      total_correct: Math.min(overallTotalQuestions, Math.max(0, Number(rawOverall.total_correct) || 0)),
      accuracy: clampPercent(Number(rawOverall.accuracy) || 0),
      last_practiced: typeof rawOverall.last_practiced === 'string' ? rawOverall.last_practiced : null,
    },
    topics,
    recent,
  };
}
