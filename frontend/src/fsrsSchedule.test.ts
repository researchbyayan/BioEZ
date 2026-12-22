import { describe, expect, it } from 'vitest';
import { State } from 'ts-fsrs';
import {
  computeQuizSummary,
  createNewFsrsState,
  formatIntervalMs,
  fromFsrsCard,
  fsrsStateLabel,
  getDueCards,
  gradeMcqAnswer,
  isCardDue,
  previewCardIntervals,
  scheduleCard,
  toFsrsCard,
} from './fsrsSchedule';

describe('fsrsSchedule (ts-fsrs wrapper)', () => {
  const baseNow = new Date('2026-05-01T12:00:00.000Z');

  it('creates a new empty FSRS state and round-trips through ts-fsrs Card', () => {
    const initial = createNewFsrsState(baseNow);
    expect(initial.state).toBe(State.New);
    expect(initial.reps).toBe(0);
    expect(initial.lapses).toBe(0);
    expect(initial.due).toBe(baseNow.toISOString());
    expect(initial.last_review).toBeNull();

    const card = toFsrsCard(initial, baseNow);
    expect(card.due).toBeInstanceOf(Date);
    expect(card.due.toISOString()).toBe(baseNow.toISOString());
    expect(card.state).toBe(State.New);

    const serialized = fromFsrsCard(card);
    expect(serialized).toEqual(initial);
  });

  it('previews intervals monotonically from Again <= Hard <= Good <= Easy', () => {
    const initial = createNewFsrsState(baseNow);
    const previews = previewCardIntervals(initial, baseNow);

    const againDue = Date.parse(previews.again.due);
    const hardDue = Date.parse(previews.hard.due);
    const goodDue = Date.parse(previews.good.due);
    const easyDue = Date.parse(previews.easy.due);

    expect(againDue).toBeGreaterThan(baseNow.getTime());
    expect(againDue).toBeLessThanOrEqual(hardDue);
    expect(hardDue).toBeLessThanOrEqual(goodDue);
    expect(goodDue).toBeLessThanOrEqual(easyDue);
    expect(previews.easy.state.state).toBe(State.Review);
    expect(previews.easy.intervalLabel).toMatch(/d$/);
  });

  it('advances stability/reps on Good & Easy and increments lapses on Again after graduation', () => {
    const initial = createNewFsrsState(baseNow);

    // Easy graduates a new card immediately into Review state.
    const graduated = scheduleCard(initial, 'easy', baseNow);
    expect(graduated.state.reps).toBe(1);
    expect(graduated.state.lapses).toBe(0);
    expect(graduated.state.state).toBe(State.Review);
    expect(graduated.state.stability).toBeGreaterThan(0);
    expect(graduated.state.last_review).toBe(baseNow.toISOString());

    // Review again on its due date with Good -> longer interval and reps=2.
    const secondReviewAt = new Date(graduated.due);
    const second = scheduleCard(graduated.state, 'good', secondReviewAt);
    expect(second.state.reps).toBe(2);
    expect(second.state.lapses).toBe(0);
    expect(Date.parse(second.due) - secondReviewAt.getTime()).toBeGreaterThan(
      Date.parse(graduated.due) - baseNow.getTime(),
    );

    // Lapse with Again -> increments lapses and moves to Relearning.
    const lapseAt = new Date(second.due);
    const lapsed = scheduleCard(second.state, 'again', lapseAt);
    expect(lapsed.state.reps).toBe(3);
    expect(lapsed.state.lapses).toBe(1);
    expect(lapsed.state.state).toBe(State.Relearning);
    expect(fsrsStateLabel(lapsed.state.state)).toBe('Relearning');
  });

  it('filters and sorts due cards earliest-first', () => {
    const cards = [
      { id: 'future', due: '2026-05-05T12:00:00.000Z', created: '2026-05-01T00:00:00.000Z' },
      { id: 'now', due: '2026-05-01T12:00:00.000Z', created: '2026-05-01T01:00:00.000Z' },
      { id: 'overdue', due: '2026-04-30T10:00:00.000Z', created: '2026-05-01T02:00:00.000Z' },
    ];

    expect(isCardDue(cards[0], baseNow)).toBe(false);
    expect(isCardDue(cards[1], baseNow)).toBe(true);
    expect(isCardDue(cards[2], baseNow)).toBe(true);

    const due = getDueCards(cards, baseNow);
    expect(due.map((c) => c.id)).toEqual(['overdue', 'now']);
  });

  it('formats intervals clearly across minutes, hours, days, months, and years', () => {
    expect(formatIntervalMs(15_000)).toBe('< 1m');
    expect(formatIntervalMs(10 * 60_000)).toBe('10m');
    expect(formatIntervalMs(3 * 3_600_000)).toBe('3h');
    expect(formatIntervalMs(4 * 86_400_000)).toBe('4d');
    expect(formatIntervalMs(60 * 86_400_000)).toBe('2mo');
    expect(formatIntervalMs(400 * 86_400_000)).toBe('1.1y');
  });

  it('auto-grades MCQ questions and summarizes quiz scores', () => {
    const q = {
      id: 'q-mcq-1',
      options: ['Transcription', 'Translation', 'Replication', 'Transduction'],
      correct_index: 1,
      explanation: 'Ribosomes synthesize proteins from mRNA during translation.',
    };

    const right = gradeMcqAnswer(q, 1);
    expect(right.correct).toBe(true);
    expect(right.score).toBe(1);
    expect(right.correct_option).toBe('Translation');

    const wrong = gradeMcqAnswer(q, 0);
    expect(wrong.correct).toBe(false);
    expect(wrong.score).toBe(0);
    expect(wrong.correct_index).toBe(1);

    expect(() => gradeMcqAnswer(q, 9)).toThrow(RangeError);

    const summary = computeQuizSummary([
      { correct: true, score: 1 },
      { correct: false, score: 0.5 },
      { correct: false, score: 0 },
    ]);
    expect(summary).toEqual({ correct: 1, total: 3, score: 0.5, percent: 50 });
  });
});
