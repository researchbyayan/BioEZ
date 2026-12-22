import {describe, expect, it} from 'vitest';
import {
  MAX_WRONG_TRIES,
  classificationLabel,
  classificationTone,
  formatAttemptsLabel,
  formatScorePercent,
  formatStepLabel,
  getStepActionAvailability,
  normalizeTutorAction,
  normalizeTutorClass,
  normalizeTutorState,
  parseControlBlock,
  stepProgressPercent,
  stripControlBlock,
  type TutorSessionState,
} from './tutor';

function sampleSession(overrides: Partial<TutorSessionState> = {}): TutorSessionState {
  return {
    id: 'sess-1',
    conversation_id: null,
    question: 'How does cellular respiration make ATP?',
    topic: 'Cellular Respiration',
    level: 'undergraduate',
    step: 2,
    total_steps: 4,
    state: 'active',
    wrong_tries: 1,
    max_wrong_tries: MAX_WRONG_TRIES,
    hints_used: 0,
    can_go_back: true,
    can_advance: false,
    score: 0.25,
    steps: [
      {
        index: 1,
        title: 'Glycolysis',
        question: 'Where does glycolysis occur?',
        wrong_tries: 0,
        max_wrong_tries: 3,
        hints_used: 0,
        hints_available: 2,
        solved: true,
        revealed: false,
        score: 1,
        answer: null,
      },
      {
        index: 2,
        title: 'Krebs cycle',
        question: 'What carriers are reduced?',
        wrong_tries: 1,
        max_wrong_tries: 3,
        hints_used: 0,
        hints_available: 2,
        solved: false,
        revealed: false,
        score: null,
        answer: null,
      },
      {
        index: 3,
        title: 'ETC',
        question: 'What builds the proton gradient?',
        wrong_tries: 0,
        max_wrong_tries: 3,
        hints_used: 0,
        hints_available: 2,
        solved: false,
        revealed: false,
        score: null,
        answer: null,
      },
      {
        index: 4,
        title: 'ATP synthase',
        question: 'How does proton flow drive ATP synthesis?',
        wrong_tries: 0,
        max_wrong_tries: 3,
        hints_used: 0,
        hints_available: 2,
        solved: false,
        revealed: false,
        score: null,
        answer: null,
      },
    ],
    turns: [],
    control: {
      class: 'wrong',
      action: 'hint',
      step: 2,
      total_steps: 4,
      state: 'active',
    },
    created: '2026-12-22T00:00:00Z',
    updated: '2026-12-22T00:00:00Z',
    ...overrides,
  };
}

describe('tutor helpers', () => {
  it('formats step labels accurately and clamps bounds', () => {
    expect(formatStepLabel(2, 4)).toBe('Step 2 of 4');
    expect(formatStepLabel(0, 4)).toBe('Step 1 of 4');
    expect(formatStepLabel(9, 4)).toBe('Step 4 of 4');
  });

  it('normalizes classifications, actions, and states including aliases', () => {
    expect(normalizeTutorClass('partly right')).toBe('partly_right');
    expect(normalizeTutorClass('off-topic')).toBe('off_topic');
    expect(normalizeTutorClass('asks for help')).toBe('asks_for_help');
    expect(normalizeTutorClass('correct')).toBe('right');
    expect(normalizeTutorClass('unknown-value')).toBe('unclear');

    expect(normalizeTutorAction('check')).toBe('check_question');
    expect(normalizeTutorAction('show_solution')).toBe('reveal');
    expect(normalizeTutorState('done')).toBe('completed');
  });

  it('maps all 6 classifications to labels and tones', () => {
    expect(classificationLabel('right')).toBe('Right');
    expect(classificationTone('right')).toBe('success');
    expect(classificationLabel('partly_right')).toBe('Partly right');
    expect(classificationTone('partly_right')).toBe('partial');
    expect(classificationLabel('wrong')).toBe('Not quite');
    expect(classificationTone('wrong')).toBe('wrong');
    expect(classificationLabel('asks_for_help')).toBe('Hint');
    expect(classificationTone('asks_for_help')).toBe('help');
    expect(classificationTone('unclear')).toBe('neutral');
    expect(classificationTone('off_topic')).toBe('neutral');
  });

  it('tracks wrong tries and reveal threshold cleanly', () => {
    expect(formatAttemptsLabel(0)).toBe('0/3 tries');
    expect(formatAttemptsLabel(1)).toBe('1/3 try');
    expect(formatAttemptsLabel(2)).toBe('2/3 tries');
    expect(formatAttemptsLabel(3, 3, true)).toBe('Solution revealed');
    expect(formatScorePercent(0.6667)).toBe('67%');
  });

  it('computes progress percentage across active, revealed, and completed states', () => {
    expect(stepProgressPercent(1, 4, 'active')).toBeGreaterThan(0);
    expect(stepProgressPercent(2, 4, 'active')).toBeLessThan(stepProgressPercent(2, 4, 'revealed'));
    expect(stepProgressPercent(4, 4, 'completed')).toBe(100);
  });

  it('extracts and strips control JSON blocks from tutor replies', () => {
    const raw = [
      '```tutor-control',
      '{"class":"partly right","action":"check_question","step":2,"total_steps":4,"state":"active"}',
      '```',
      'Nice start! Which other electron carrier enters the chain?',
    ].join('\n');

    const {control, text} = parseControlBlock(raw);
    expect(control).toEqual({
      class: 'partly_right',
      action: 'check_question',
      step: 2,
      total_steps: 4,
      state: 'active',
    });
    expect(text).toBe('Nice start! Which other electron carrier enters the chain?');
    expect(stripControlBlock(raw)).toBe('Nice start! Which other electron carrier enters the chain?');

    const tagged = '<tutor_control>{"class":"wrong","action":"hint","step":1,"total_steps":3,"state":"active"}</tutor_control>\nTry thinking about membrane location.';
    expect(parseControlBlock(tagged).control?.class).toBe('wrong');
    expect(stripControlBlock(tagged)).toBe('Try thinking about membrane location.');

    const plain = 'Ordinary markdown without a control block.';
    expect(parseControlBlock(plain)).toEqual({control: null, text: plain});
  });

  it('derives step button availability accurately', () => {
    const active = sampleSession();
    expect(getStepActionAvailability(active)).toEqual({
      canHint: true,
      canShowSolution: true,
      canGoBack: true,
      canAdvance: false,
      canReset: true,
      canReply: true,
    });

    const firstStep = sampleSession({step: 1, can_go_back: false});
    expect(getStepActionAvailability(firstStep).canGoBack).toBe(false);

    const revealed = sampleSession({state: 'revealed', can_advance: true});
    expect(getStepActionAvailability(revealed)).toMatchObject({
      canHint: false,
      canShowSolution: false,
      canAdvance: true,
      canReply: true,
    });

    const completed = sampleSession({step: 4, state: 'completed', can_advance: false});
    expect(getStepActionAvailability(completed)).toMatchObject({
      canHint: false,
      canShowSolution: false,
      canAdvance: false,
      canReply: false,
    });

    expect(getStepActionAvailability(active, true)).toMatchObject({
      canHint: false,
      canShowSolution: false,
      canGoBack: false,
      canReply: false,
    });
  });
});
