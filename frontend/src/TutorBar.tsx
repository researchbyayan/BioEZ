import {useEffect, useRef, useState, type FormEvent} from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import {
  MAX_WRONG_TRIES,
  classificationLabel,
  classificationTone,
  formatAttemptsLabel,
  formatScorePercent,
  formatStepLabel,
  getStepActionAvailability,
  stepProgressPercent,
  stripControlBlock,
  type TutorLevel,
  type TutorNavAction,
  type TutorSessionState,
  type TutorTurnResponse,
} from './tutor';
import './tutor.css';

export interface TutorBarProps {
  session: TutorSessionState;
  busy?: boolean;
  onAction: (action: TutorNavAction) => void;
}

/**
 * Displays "Step X of Y", current step title, classification pill, wrong-tries indicator,
 * progress bar, and Hint / Show solution / Go back (+ Next step when revealed) buttons.
 */
export function TutorBar({session, busy = false, onAction}: TutorBarProps) {
  const currentStep = session.steps[session.step - 1];
  const stepLabel = formatStepLabel(session.step, session.total_steps);
  const progressPct = stepProgressPercent(session.step, session.total_steps, session.state);
  const maxTries = session.max_wrong_tries || MAX_WRONG_TRIES;
  const isRevealed = session.state === 'revealed' || Boolean(currentStep?.revealed);
  const isCompleted = session.state === 'completed';
  const attemptsLabel = isCompleted
    ? `Completed · ${formatScorePercent(session.score)}`
    : formatAttemptsLabel(session.wrong_tries, maxTries, isRevealed);

  const availability = getStepActionAvailability(session, busy);
  const showClassification =
    session.control &&
    session.control.action !== 'plan' &&
    session.control.action !== 'go_back';

  return (
    <section className="tutor-bar" aria-label="Guide me progress">
      <div className="tutor-bar-top">
        <div className="tutor-bar-heading">
          <span className="tutor-step-badge">{stepLabel}</span>
          {currentStep?.title ? (
            <span className="tutor-step-title" title={currentStep.title}>
              {currentStep.title}
            </span>
          ) : null}
          {showClassification && session.control ? (
            <span
              className={`tutor-class-pill tone-${classificationTone(session.control.class)}`}
              data-class={session.control.class}
            >
              {classificationLabel(session.control.class)}
            </span>
          ) : null}
        </div>

        <div className="tutor-bar-meta">
          {!isCompleted ? (
            <span
              className="tutor-attempts"
              title={`The full step answer unlocks automatically after ${maxTries} unsuccessful tries.`}
            >
              <span className="tutor-attempt-dots" aria-hidden="true">
                {Array.from({length: maxTries}, (_, i) => (
                  <span
                    key={i}
                    className={`tutor-dot${i < session.wrong_tries ? ' is-used' : ''}${
                      isRevealed ? ' is-revealed' : ''
                    }`}
                  />
                ))}
              </span>
              <span>{attemptsLabel}</span>
            </span>
          ) : (
            <span className="tutor-attempts is-complete">{attemptsLabel}</span>
          )}
        </div>
      </div>

      <div
        className="tutor-progress-track"
        role="progressbar"
        aria-valuenow={progressPct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`${stepLabel} progress`}
      >
        <div className="tutor-progress-fill" style={{width: `${progressPct}%`}} />
      </div>

      <div className="tutor-bar-actions">
        <button
          type="button"
          className="tutor-action-btn"
          disabled={!availability.canGoBack}
          onClick={() => onAction('go_back')}
        >
          <i className="fas fa-arrow-left" aria-hidden="true" />
          <span>Go back</span>
        </button>

        <button
          type="button"
          className="tutor-action-btn"
          disabled={!availability.canHint}
          onClick={() => onAction('hint')}
        >
          <i className="fas fa-lightbulb" aria-hidden="true" />
          <span>Hint</span>
        </button>

        <button
          type="button"
          className={`tutor-action-btn${
            session.wrong_tries >= maxTries - 1 && !isRevealed ? ' is-highlighted' : ''
          }`}
          disabled={!availability.canShowSolution}
          onClick={() => onAction('show_solution')}
        >
          <i className="fas fa-eye" aria-hidden="true" />
          <span>Show solution</span>
        </button>

        {availability.canAdvance ? (
          <button
            type="button"
            className="tutor-action-btn is-primary"
            onClick={() => onAction('next')}
          >
            <span>Next step</span>
            <i className="fas fa-arrow-right" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </section>
  );
}

export type TutorRequestFn = <T = unknown>(command: string, payload?: unknown) => Promise<T>;

export interface GuideMePanelProps {
  request?: TutorRequestFn;
  level?: TutorLevel;
  conversationId?: string | null;
  initialQuestion?: string;
}

const STARTER_QUESTIONS = [
  'Explain how ATP is made during cellular respiration',
  'Walk me through DNA replication step by step',
  'How does an action potential travel along a neuron?',
  'How do enzymes lower activation energy?',
];

/**
 * Self-contained Guide Me panel for the Study window ("Guide me" tab).
 * Uses `request` (defaults to `window.bioez.request`) and embeds `TutorBar`.
 */
export function GuideMePanel({
  request,
  level = 'undergraduate',
  conversationId = null,
  initialQuestion = '',
}: GuideMePanelProps) {
  const [question, setQuestion] = useState(initialQuestion);
  const [reply, setReply] = useState('');
  const [session, setSession] = useState<TutorSessionState | null>(null);
  const [recentSessions, setRecentSessions] = useState<TutorSessionState[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const transcriptEnd = useRef<HTMLDivElement>(null);

  const invoke = async <T,>(command: string, payload?: unknown): Promise<T> => {
    const fn =
      request ??
      ((cmd: string, body?: unknown) =>
        (window.bioez.request as unknown as TutorRequestFn)(cmd, body));
    return fn<T>(command, payload);
  };

  useEffect(() => {
    let active = true;
    invoke<TutorSessionState[]>('tutorList', conversationId ? {conversation_id: conversationId} : undefined)
      .then((items) => {
        if (active && Array.isArray(items)) setRecentSessions(items);
      })
      .catch(() => {
        // Ignore initial load errors when backend/model is not yet configured.
      });
    return () => {
      active = false;
    };
  }, [conversationId]);

  useEffect(() => {
    transcriptEnd.current?.scrollIntoView({behavior: 'smooth', block: 'end'});
  }, [session?.turns.length]);

  const startSession = async (targetQuestion: string) => {
    const clean = targetQuestion.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await invoke<TutorTurnResponse>('tutorStart', {
        question: clean,
        conversation_id: conversationId,
        level,
      });
      setSession(result.session);
      setQuestion('');
      setReply('');
      setRecentSessions((prev) => [
        result.session,
        ...prev.filter((item) => item.id !== result.session.id),
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not start Guide me session.');
    } finally {
      setBusy(false);
    }
  };

  const handleStartSubmit = (event: FormEvent) => {
    event.preventDefault();
    void startSession(question);
  };

  const handleReplySubmit = async (event: FormEvent) => {
    event.preventDefault();
    const clean = reply.trim();
    if (!session || !clean || busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await invoke<TutorTurnResponse>('tutorReply', {
        id: session.id,
        text: clean,
      });
      setSession(result.session);
      setReply('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not check your reply.');
    } finally {
      setBusy(false);
    }
  };

  const handleNavAction = async (action: TutorNavAction) => {
    if (!session || busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await invoke<TutorTurnResponse>('tutorAction', {
        id: session.id,
        action,
      });
      setSession(result.session);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not perform tutor action.');
    } finally {
      setBusy(false);
    }
  };

  if (!session) {
    return (
      <div className="tutor-panel">
        <div className="tutor-panel-intro">
          <span className="eyebrow">Socratic step-by-step tutor</span>
          <h3>Guide me</h3>
          <p>
            Ask any biology question. BioEZ breaks it into guided steps, checks each answer,
            gives hints when you get stuck, and holds back the solution until 3 tries.
          </p>
        </div>

        {error ? <p className="notice error">{error}</p> : null}

        <form className="tutor-start-form" onSubmit={handleStartSubmit}>
          <textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a biology question to work through step by step..."
            rows={3}
            disabled={busy}
          />
          <div className="tutor-start-footer">
            <span className="tutor-hint-note">
              Score each step once: 100% unaided · 50% with help · 0% if revealed
            </span>
            <button
              type="submit"
              className="tutor-action-btn is-primary"
              disabled={busy || !question.trim()}
            >
              {busy ? 'Planning steps…' : 'Start Guide me'}
            </button>
          </div>
        </form>

        <div className="tutor-starters">
          <span className="tutor-section-label">Try a starter question</span>
          <div className="tutor-starter-grid">
            {STARTER_QUESTIONS.map((item) => (
              <button
                key={item}
                type="button"
                className="tutor-starter-chip"
                disabled={busy}
                onClick={() => void startSession(item)}
              >
                {item}
              </button>
            ))}
          </div>
        </div>

        {recentSessions.length > 0 ? (
          <div className="tutor-recent">
            <span className="tutor-section-label">Recent sessions</span>
            <div className="tutor-recent-list">
              {recentSessions.slice(0, 5).map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className="tutor-recent-item"
                  onClick={() => setSession(item)}
                >
                  <strong>{item.topic || item.question}</strong>
                  <small>
                    {formatStepLabel(item.step, item.total_steps)} ·{' '}
                    {item.state === 'completed'
                      ? `Completed (${formatScorePercent(item.score)})`
                      : 'In progress'}
                  </small>
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    );
  }

  const availability = getStepActionAvailability(session, busy);

  return (
    <div className="tutor-panel is-session">
      <div className="tutor-session-header">
        <div className="tutor-session-topic">
          <span className="eyebrow">{session.topic}</span>
          <p className="tutor-session-question">{session.question}</p>
        </div>
        <button
          type="button"
          className="tutor-action-btn"
          disabled={busy}
          onClick={() => {
            setSession(null);
            setError('');
          }}
        >
          <i className="fas fa-plus" aria-hidden="true" />
          <span>New question</span>
        </button>
      </div>

      <TutorBar session={session} busy={busy} onAction={(action) => void handleNavAction(action)} />

      {error ? <p className="notice error">{error}</p> : null}

      <div className="tutor-transcript" role="log" aria-live="polite">
        {session.turns.map((turn) => {
          const cleanText = stripControlBlock(turn.text);
          return (
            <div key={turn.id} className={`tutor-turn is-${turn.role}`}>
              <div className="tutor-turn-bubble">
                {turn.role === 'tutor' ? (
                  <div className="tutor-markdown">
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm, remarkMath]}
                      rehypePlugins={[
                        [
                          rehypeKatex,
                          {
                            trust: false,
                            strict: 'ignore',
                            throwOnError: false,
                            maxExpand: 1000,
                            maxSize: 20,
                          },
                        ],
                      ]}
                      skipHtml
                    >
                      {cleanText}
                    </ReactMarkdown>
                  </div>
                ) : (
                  cleanText.split('\n\n').map((para, idx) => <p key={idx}>{para}</p>)
                )}
              </div>
            </div>
          );
        })}
        {busy ? <div className="tutor-thinking">Checking your answer…</div> : null}
        <div ref={transcriptEnd} />
      </div>

      {session.state === 'completed' ? (
        <div className="tutor-complete-card">
          <div>
            <strong>Session complete · {formatScorePercent(session.score)}</strong>
            <div className="tutor-step-scores">
              {session.steps.map((s) => (
                <span key={s.index} className="tutor-score-chip">
                  Step {s.index}: {s.score !== null ? formatScorePercent(s.score) : '0%'}
                </span>
              ))}
            </div>
          </div>
          <div className="tutor-complete-actions">
            <button
              type="button"
              className="tutor-action-btn"
              disabled={busy}
              onClick={() => void handleNavAction('reset')}
            >
              <i className="fas fa-redo" aria-hidden="true" />
              <span>Retry</span>
            </button>
            <button
              type="button"
              className="tutor-action-btn is-primary"
              disabled={busy}
              onClick={() => setSession(null)}
            >
              <span>Ask another</span>
            </button>
          </div>
        </div>
      ) : (
        <form className="tutor-reply-form" onSubmit={(e) => void handleReplySubmit(e)}>
          <input
            type="text"
            value={reply}
            onChange={(e) => setReply(e.target.value)}
            placeholder={
              session.state === 'revealed'
                ? 'Click Next step or type to continue…'
                : 'Type your answer for this step…'
            }
            disabled={!availability.canReply}
          />
          <button
            type="submit"
            className="tutor-action-btn is-primary"
            disabled={!availability.canReply || !reply.trim()}
          >
            <span>Check</span>
            <i className="fas fa-paper-plane" aria-hidden="true" />
          </button>
        </form>
      )}
    </div>
  );
}
