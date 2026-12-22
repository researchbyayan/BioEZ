import {
  createEmptyCard,
  fsrs,
  Rating,
  State,
  type Card,
  type Grade,
  type RecordLogItem,
} from 'ts-fsrs';

export type ReviewRating = 'again' | 'hard' | 'good' | 'easy';

export const REVIEW_RATINGS: readonly ReviewRating[] = ['again', 'hard', 'good', 'easy'] as const;

export interface StoredFsrsState {
  due: string;
  stability: number;
  difficulty: number;
  scheduled_days: number;
  learning_steps: number;
  reps: number;
  lapses: number;
  state: number;
  last_review?: string | null;
}

export interface Flashcard {
  id: string;
  topic: string;
  front: string;
  back: string;
  hint?: string;
  conversation_id?: string | null;
  due: string;
  fsrs: StoredFsrsState;
  reps: number;
  lapses: number;
  state: number;
  last_review?: string | null;
  created: string;
  updated: string;
}

export interface FlashcardListResponse {
  cards: Flashcard[];
  due_count: number;
  total_count: number;
  topics: string[];
}

export interface McqQuestion {
  id: string;
  kind: 'mcq';
  prompt: string;
  options: string[];
  correct_index: number;
  explanation?: string;
}

export interface ShortAnswerQuestion {
  id: string;
  kind: 'short_answer';
  prompt: string;
  model_answer: string;
  rubric: string[];
  explanation?: string;
}

export type QuizQuestion = McqQuestion | ShortAnswerQuestion;

export interface StudyQuiz {
  id: string;
  topic: string;
  title: string;
  conversation_id?: string | null;
  questions: QuizQuestion[];
  created: string;
  completed_at?: string | null;
  last_score?: number | null;
}

export interface RubricBreakdownItem {
  criterion: string;
  met: boolean;
  note?: string;
}

export interface QuestionGradeResult {
  question_id: string;
  kind: 'mcq' | 'short_answer';
  correct: boolean;
  score: number;
  selected_index?: number;
  correct_index?: number;
  correct_option?: string;
  answer?: string;
  feedback: string;
  explanation?: string;
  model_answer?: string;
  rubric?: string[];
  matched_criteria?: string[];
  missed_criteria?: string[];
  rubric_breakdown?: RubricBreakdownItem[];
  self_graded?: boolean;
  grading_failed?: boolean;
  error?: string;
}

export interface QuizCompletionResult {
  quiz_id: string;
  topic: string;
  total: number;
  correct: number;
  score: number;
  results: QuestionGradeResult[];
  quiz_result?: {
    id: string;
    topic: string;
    source: string;
    score: number;
    total: number;
    correct: number;
    created: string;
  };
}

export interface ScheduledReviewResult {
  rating: ReviewRating;
  due: string;
  intervalLabel: string;
  state: StoredFsrsState;
}

const scheduler = fsrs({ enable_fuzz: false, enable_short_term: true });

export function ratingToFsrsGrade(rating: ReviewRating): Grade {
  switch (rating) {
    case 'again':
      return Rating.Again;
    case 'hard':
      return Rating.Hard;
    case 'good':
      return Rating.Good;
    case 'easy':
      return Rating.Easy;
  }
}

export function fsrsStateLabel(state: number): 'New' | 'Learning' | 'Review' | 'Relearning' {
  switch (state) {
    case State.Learning:
      return 'Learning';
    case State.Review:
      return 'Review';
    case State.Relearning:
      return 'Relearning';
    default:
      return 'New';
  }
}

function parseDateSafe(value: string | Date | null | undefined, fallback: Date): Date {
  if (value instanceof Date && !Number.isNaN(value.getTime())) return value;
  if (typeof value === 'string' && value.trim()) {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) return parsed;
  }
  return new Date(fallback.getTime());
}

export function fromFsrsCard(card: Card): StoredFsrsState {
  return {
    due: card.due instanceof Date ? card.due.toISOString() : new Date(card.due).toISOString(),
    stability: Number(card.stability ?? 0),
    difficulty: Number(card.difficulty ?? 0),
    scheduled_days: Number(card.scheduled_days ?? 0),
    learning_steps: Number(card.learning_steps ?? 0),
    reps: Number(card.reps ?? 0),
    lapses: Number(card.lapses ?? 0),
    state: Number(card.state ?? State.New),
    last_review: card.last_review ? new Date(card.last_review).toISOString() : null,
  };
}

export function createNewFsrsState(now: Date = new Date()): StoredFsrsState {
  return fromFsrsCard(createEmptyCard(now));
}

export function toFsrsCard(state: Partial<StoredFsrsState> | null | undefined, fallbackNow: Date = new Date()): Card {
  if (!state) return createEmptyCard(fallbackNow);
  const due = parseDateSafe(state.due, fallbackNow);
  const lastReview = state.last_review ? parseDateSafe(state.last_review, fallbackNow) : undefined;
  const numericState = typeof state.state === 'number' && state.state >= 0 && state.state <= 3
    ? (state.state as State)
    : State.New;
  return {
    due,
    stability: Number.isFinite(state.stability) ? Number(state.stability) : 0,
    difficulty: Number.isFinite(state.difficulty) ? Number(state.difficulty) : 0,
    scheduled_days: Number.isFinite(state.scheduled_days) ? Number(state.scheduled_days) : 0,
    learning_steps: Number.isFinite(state.learning_steps) ? Number(state.learning_steps) : 0,
    reps: Number.isFinite(state.reps) ? Number(state.reps) : 0,
    lapses: Number.isFinite(state.lapses) ? Number(state.lapses) : 0,
    state: numericState,
    last_review: lastReview,
  };
}

export function formatIntervalMs(ms: number): string {
  const safeMs = Math.max(0, ms);
  const minutes = Math.round(safeMs / 60_000);
  if (minutes < 1) return '< 1m';
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.round(safeMs / 3_600_000);
  if (hours < 24) return `${hours}h`;
  const days = Math.round(safeMs / 86_400_000);
  if (days < 30) return `${days}d`;
  const months = Math.round(days / 30);
  if (months < 12) return `${months}mo`;
  const years = Math.round((days / 365) * 10) / 10;
  return `${years}y`;
}

function recordItemToResult(rating: ReviewRating, item: RecordLogItem, now: Date): ScheduledReviewResult {
  const nextState = fromFsrsCard(item.card);
  const diffMs = new Date(nextState.due).getTime() - now.getTime();
  return {
    rating,
    due: nextState.due,
    intervalLabel: formatIntervalMs(diffMs),
    state: nextState,
  };
}

export function scheduleCard(
  state: Partial<StoredFsrsState> | null | undefined,
  rating: ReviewRating,
  now: Date = new Date(),
): ScheduledReviewResult {
  const card = toFsrsCard(state, now);
  const grade = ratingToFsrsGrade(rating);
  const item = scheduler.next(card, now, grade);
  return recordItemToResult(rating, item, now);
}

export function previewCardIntervals(
  state: Partial<StoredFsrsState> | null | undefined,
  now: Date = new Date(),
): Record<ReviewRating, ScheduledReviewResult> {
  const card = toFsrsCard(state, now);
  const recordLog = scheduler.repeat(card, now);
  return {
    again: recordItemToResult('again', recordLog[Rating.Again], now),
    hard: recordItemToResult('hard', recordLog[Rating.Hard], now),
    good: recordItemToResult('good', recordLog[Rating.Good], now),
    easy: recordItemToResult('easy', recordLog[Rating.Easy], now),
  };
}

export function cardDueTime(card: { due?: string; fsrs?: Partial<StoredFsrsState> }): number {
  const raw = card.due ?? card.fsrs?.due;
  if (!raw) return 0;
  const parsed = Date.parse(raw);
  return Number.isNaN(parsed) ? 0 : parsed;
}

export function isCardDue(
  card: { due?: string; fsrs?: Partial<StoredFsrsState> },
  now: Date = new Date(),
): boolean {
  return cardDueTime(card) <= now.getTime();
}

export function getDueCards<T extends { due?: string; fsrs?: Partial<StoredFsrsState>; created?: string }>(
  cards: readonly T[],
  now: Date = new Date(),
): T[] {
  const nowMs = now.getTime();
  return cards
    .filter((card) => cardDueTime(card) <= nowMs)
    .sort((a, b) => {
      const diff = cardDueTime(a) - cardDueTime(b);
      if (diff !== 0) return diff;
      return (a.created ?? '').localeCompare(b.created ?? '');
    });
}

export function gradeMcqAnswer(
  question: Pick<McqQuestion, 'id' | 'options' | 'correct_index' | 'explanation'>,
  selectedIndex: number,
): QuestionGradeResult {
  if (!Number.isInteger(selectedIndex) || selectedIndex < 0 || selectedIndex >= question.options.length) {
    throw new RangeError('Selected option index is out of range.');
  }
  const correct = selectedIndex === question.correct_index;
  const correctOption = question.options[question.correct_index] ?? '';
  return {
    question_id: question.id,
    kind: 'mcq',
    correct,
    score: correct ? 1 : 0,
    selected_index: selectedIndex,
    correct_index: question.correct_index,
    correct_option: correctOption,
    feedback: question.explanation?.trim()
      || (correct ? 'Correct!' : `The correct answer is: ${correctOption}`),
    explanation: question.explanation ?? '',
  };
}

export function computeQuizSummary(
  results: readonly Pick<QuestionGradeResult, 'correct' | 'score'>[],
): { correct: number; total: number; score: number; percent: number } {
  const total = results.length;
  if (total === 0) {
    return { correct: 0, total: 0, score: 0, percent: 0 };
  }
  const correct = results.filter((r) => r.correct).length;
  const sumScore = results.reduce((acc, r) => acc + Math.max(0, Math.min(1, Number(r.score ?? 0))), 0);
  const score = Math.round((sumScore / total) * 10000) / 10000;
  return {
    correct,
    total,
    score,
    percent: Math.round(score * 100),
  };
}
