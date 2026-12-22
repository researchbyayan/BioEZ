/**
 * Pure TypeScript types and helpers for Feature 1 ("Guide me" tutor mode).
 *
 * Matches the backend contract in `backend/bioez/tutor.py` verbatim.
 */

export const MAX_WRONG_TRIES = 3;

export type TutorClass =
  | 'wrong'
  | 'partly_right'
  | 'right'
  | 'unclear'
  | 'off_topic'
  | 'asks_for_help';

export type TutorAction =
  | 'plan'
  | 'hint'
  | 'check_question'
  | 'advance'
  | 'reveal'
  | 'redirect'
  | 'go_back'
  | 'complete';

export type TutorState = 'active' | 'revealed' | 'completed';

export type TutorNavAction = 'hint' | 'show_solution' | 'go_back' | 'next' | 'reset';

export type TutorLevel = 'school' | 'undergraduate' | 'graduate';

export interface TutorControl {
  class: TutorClass;
  action: TutorAction;
  step: number;
  total_steps: number;
  state: TutorState;
}

export interface TutorStepSummary {
  index: number;
  title: string;
  question: string;
  wrong_tries: number;
  max_wrong_tries: number;
  hints_used: number;
  hints_available: number;
  solved: boolean;
  revealed: boolean;
  score: number | null;
  /** Always null until backend marks the step revealed. */
  answer: string | null;
}

export interface TutorTurn {
  id: string;
  role: 'user' | 'tutor';
  text: string;
  control?: TutorControl | null;
  created: string;
}

export interface TutorSessionState {
  id: string;
  conversation_id: string | null;
  question: string;
  topic: string;
  level: TutorLevel;
  step: number;
  total_steps: number;
  state: TutorState;
  wrong_tries: number;
  max_wrong_tries: number;
  hints_used: number;
  can_go_back: boolean;
  can_advance: boolean;
  score: number;
  steps: TutorStepSummary[];
  turns: TutorTurn[];
  control: TutorControl | null;
  created: string;
  updated: string;
}

export interface TutorTurnResponse {
  session: TutorSessionState;
  reply: string;
  control: TutorControl;
}

export type TutorPillTone = 'success' | 'partial' | 'wrong' | 'neutral' | 'help';

const CLASS_ALIASES: Record<string, TutorClass> = {
  wrong: 'wrong',
  incorrect: 'wrong',
  partly_right: 'partly_right',
  'partly right': 'partly_right',
  'partly-right': 'partly_right',
  partially_right: 'partly_right',
  partial: 'partly_right',
  right: 'right',
  correct: 'right',
  unclear: 'unclear',
  ambiguous: 'unclear',
  off_topic: 'off_topic',
  'off-topic': 'off_topic',
  'off topic': 'off_topic',
  asks_for_help: 'asks_for_help',
  'asks for help': 'asks_for_help',
  'asks-for-help': 'asks_for_help',
  help: 'asks_for_help',
};

const ACTION_ALIASES: Record<string, TutorAction> = {
  plan: 'plan',
  hint: 'hint',
  check_question: 'check_question',
  check: 'check_question',
  advance: 'advance',
  next: 'advance',
  reveal: 'reveal',
  show_solution: 'reveal',
  redirect: 'redirect',
  go_back: 'go_back',
  back: 'go_back',
  complete: 'complete',
  done: 'complete',
};

const STATE_ALIASES: Record<string, TutorState> = {
  active: 'active',
  revealed: 'revealed',
  completed: 'completed',
  complete: 'completed',
  done: 'completed',
};

export function normalizeTutorClass(value: unknown, fallback: TutorClass = 'unclear'): TutorClass {
  if (typeof value !== 'string') return fallback;
  const key = value.trim().toLowerCase().replace(/\s+/g, ' ');
  return CLASS_ALIASES[key] ?? CLASS_ALIASES[key.replace(/[-\s]+/g, '_')] ?? fallback;
}

export function normalizeTutorAction(value: unknown, fallback: TutorAction = 'hint'): TutorAction {
  if (typeof value !== 'string') return fallback;
  const key = value.trim().toLowerCase().replace(/[-\s]+/g, '_');
  return ACTION_ALIASES[key] ?? fallback;
}

export function normalizeTutorState(value: unknown, fallback: TutorState = 'active'): TutorState {
  if (typeof value !== 'string') return fallback;
  const key = value.trim().toLowerCase().replace(/[-\s]+/g, '_');
  return STATE_ALIASES[key] ?? fallback;
}

export function formatStepLabel(step: number, totalSteps: number): string {
  const safeTotal = Math.max(1, Math.floor(totalSteps || 1));
  const safeStep = Math.min(safeTotal, Math.max(1, Math.floor(step || 1)));
  return `Step ${safeStep} of ${safeTotal}`;
}

export function classificationLabel(cls: TutorClass): string {
  switch (cls) {
    case 'right':
      return 'Right';
    case 'partly_right':
      return 'Partly right';
    case 'wrong':
      return 'Not quite';
    case 'unclear':
      return 'Unclear';
    case 'off_topic':
      return 'Off topic';
    case 'asks_for_help':
      return 'Hint';
  }
}

export function classificationTone(cls: TutorClass): TutorPillTone {
  switch (cls) {
    case 'right':
      return 'success';
    case 'partly_right':
      return 'partial';
    case 'wrong':
      return 'wrong';
    case 'asks_for_help':
      return 'help';
    case 'unclear':
    case 'off_topic':
      return 'neutral';
  }
}

export function formatAttemptsLabel(
  wrongTries: number,
  maxTries = MAX_WRONG_TRIES,
  revealed = false,
): string {
  if (revealed) return 'Solution revealed';
  const clamped = Math.max(0, Math.min(maxTries, Math.floor(wrongTries)));
  if (clamped === 0) return `0/${maxTries} tries`;
  return `${clamped}/${maxTries} ${clamped === 1 ? 'try' : 'tries'}`;
}

export function stepProgressPercent(step: number, totalSteps: number, state: TutorState): number {
  const safeTotal = Math.max(1, totalSteps);
  if (state === 'completed') return 100;
  const completedSteps = Math.max(0, Math.min(safeTotal, step - 1));
  const inProgressBoost = state === 'revealed' ? 1 : 0.35;
  return Math.min(100, Math.round(((completedSteps + inProgressBoost) / safeTotal) * 100));
}

export function formatScorePercent(score: number): string {
  const pct = Math.max(0, Math.min(100, Math.round((score || 0) * 100)));
  return `${pct}%`;
}

export function getStepActionAvailability(session: TutorSessionState, busy = false) {
  const current = session.steps[session.step - 1];
  const isCompleted = session.state === 'completed';
  const isRevealed = session.state === 'revealed' || Boolean(current?.revealed);
  return {
    canHint: !busy && !isCompleted && !isRevealed,
    canShowSolution: !busy && !isCompleted && !isRevealed,
    canGoBack: !busy && session.can_go_back && session.step > 1,
    canAdvance: !busy && session.can_advance && session.step < session.total_steps,
    canReset: !busy,
    canReply: !busy && !isCompleted,
  };
}

/**
 * Defensive client-side parser and stripper for JSON control blocks.
 * The backend already strips control blocks, so this acts as an extra safeguard.
 */
export function parseControlBlock(
  raw: string,
  defaults: { step?: number; total_steps?: number } = {},
): { control: TutorControl | null; text: string } {
  const input = (raw || '').trim();
  if (!input) return { control: null, text: '' };

  const fenceRe = /```(?:tutor[-_]?control|control|json)?\s*\n?\s*(\{[\s\S]*?\})\s*\n?```/i;
  const fenceMatch = fenceRe.exec(input);
  let parsedObj: Record<string, unknown> | null = null;
  let visible = input;

  if (fenceMatch) {
    try {
      const candidate = JSON.parse(fenceMatch[1]);
      if (isControlObject(candidate)) {
        parsedObj = candidate;
        visible = (input.slice(0, fenceMatch.index) + '\n' + input.slice(fenceMatch.index + fenceMatch[0].length)).trim();
      }
    } catch {
      // Fall through to tag / raw JSON inspection.
    }
  }

  if (!parsedObj) {
    const tagRe = /<(?:tutor[-_]?control|control)>\s*(\{[\s\S]*?\})\s*<\/(?:tutor[-_]?control|control)>/i;
    const tagMatch = tagRe.exec(input);
    if (tagMatch) {
      try {
        const candidate = JSON.parse(tagMatch[1]);
        if (isControlObject(candidate)) {
          parsedObj = candidate;
          visible = (input.slice(0, tagMatch.index) + '\n' + input.slice(tagMatch.index + tagMatch[0].length)).trim();
        }
      } catch {
        // Ignore malformed tag content.
      }
    }
  }

  visible = visible.replace(/\n{3,}/g, '\n\n').trim();
  if (!parsedObj) {
    return { control: null, text: visible };
  }

  const rawStep = Number(parsedObj.step ?? defaults.step ?? 1);
  const rawTotal = Number(parsedObj.total_steps ?? defaults.total_steps ?? 1);

  return {
    control: {
      class: normalizeTutorClass(parsedObj.class ?? parsedObj.classification, 'unclear'),
      action: normalizeTutorAction(parsedObj.action, 'hint'),
      step: Number.isFinite(rawStep) && rawStep >= 1 ? Math.floor(rawStep) : 1,
      total_steps: Number.isFinite(rawTotal) && rawTotal >= 1 ? Math.floor(rawTotal) : 1,
      state: normalizeTutorState(parsedObj.state, 'active'),
    },
    text: visible,
  };
}

export function stripControlBlock(markdown: string): string {
  return parseControlBlock(markdown).text;
}

function isControlObject(value: unknown): value is Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const obj = value as Record<string, unknown>;
  const keys = ['class', 'classification', 'action', 'step', 'total_steps', 'state'];
  return keys.filter((k) => k in obj).length >= 2;
}
