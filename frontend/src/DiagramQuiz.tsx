import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { DiagramViewer, webgl, type QuizFeedback } from './DiagramExplorer';
import {
  DEFAULT_ROUND_SIZE,
  MAX_MISSES_BEFORE_REVEAL,
  buildQuizRound,
  buildQuizTargets,
  checkPartClick,
  computeRoundSummary,
  filterDiagrams,
  getQuizzableDiagrams,
  groupDiagramsBySystem,
  type CatalogDiagram,
  type DiagramQuizResultRecord,
  type QuestionOutcome,
  type QuizRoundSummary,
  type QuizTarget,
} from './diagramQuizCore';
import './diagram-quiz.css';

export type DiagramQuizRequestFn = <T = unknown>(command: string, payload?: unknown) => Promise<T>;

export interface DiagramQuizProps {
  initialDiagramId?: string;
  initialTopic?: string;
  request?: DiagramQuizRequestFn;
  onComplete?: (summary: QuizRoundSummary, saved?: DiagramQuizResultRecord | null) => void;
}

const FEATURED_IDS = new Set(['human-skeleton', 'ls-heart', 'animal-cell', 'human-body']);
const ORGANISMS = ['All', 'Human', 'Plants', 'Bacteria'] as const;
const ROUND_SIZES = [5, 8, 12] as const;

interface FeedbackBanner {
  status: 'correct' | 'wrong' | 'reveal';
  message: string;
}

function getDefaultRequest(): DiagramQuizRequestFn | null {
  const bioez = (window as unknown as { bioez?: { request?: DiagramQuizRequestFn } }).bioez;
  return typeof bioez?.request === 'function' ? bioez.request.bind(bioez) : null;
}

export function DiagramQuiz({
  initialDiagramId,
  initialTopic,
  request,
  onComplete,
}: DiagramQuizProps) {
  const allDiagrams = useMemo(() => {
    // Without WebGL a 3D model cannot be drawn, so there would be nothing to click.
    const can3d = webgl();
    return getQuizzableDiagrams().filter(d => can3d || d.kind !== 'model');
  }, []);
  const targetCounts = useMemo(
    () => new Map(allDiagrams.map(d => [d.id, buildQuizTargets(d).length])),
    [allDiagrams]
  );

  // Picker filter state
  const [query, setQuery] = useState(initialTopic || '');
  const [kindFilter, setKindFilter] = useState<'all' | 'model' | 'section'>('all');
  const [organism, setOrganism] = useState<(typeof ORGANISMS)[number]>('All');
  const [roundSize, setRoundSize] = useState<number>(DEFAULT_ROUND_SIZE);

  // Active quiz state
  const [diagram, setDiagram] = useState<CatalogDiagram | null>(() =>
    initialDiagramId ? allDiagrams.find(d => d.id === initialDiagramId) ?? null : null
  );
  const [questions, setQuestions] = useState<QuizTarget[]>(() => {
    const start = initialDiagramId ? allDiagrams.find(d => d.id === initialDiagramId) : null;
    return start ? buildQuizRound(start, { count: DEFAULT_ROUND_SIZE }) : [];
  });
  const [index, setIndex] = useState(0);
  const [misses, setMisses] = useState(0);
  const [streak, setStreak] = useState(0);
  const [outcomes, setOutcomes] = useState<QuestionOutcome[]>([]);
  const [locked, setLocked] = useState(false);
  const [feedback, setFeedback] = useState<QuizFeedback | null>(null);
  const [banner, setBanner] = useState<FeedbackBanner | null>(null);
  const [summary, setSummary] = useState<QuizRoundSummary | null>(null);
  const [saveState, setSaveState] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [saveError, setSaveError] = useState('');

  const autoAdvanceRef = useRef<number | null>(null);

  const clearAutoAdvance = useCallback(() => {
    if (autoAdvanceRef.current !== null) {
      window.clearTimeout(autoAdvanceRef.current);
      autoAdvanceRef.current = null;
    }
  }, []);

  useEffect(() => clearAutoAdvance, [clearAutoAdvance]);

  const currentQuestion = questions[index] ?? null;

  const persistSummary = useCallback(
    async (roundSummary: QuizRoundSummary) => {
      const req = request ?? getDefaultRequest();
      if (!req) {
        setSaveState('idle');
        onComplete?.(roundSummary, null);
        return;
      }
      setSaveState('saving');
      setSaveError('');
      try {
        const saved = await req<DiagramQuizResultRecord>('recordQuizResult', {
          source: 'diagram_quiz',
          correct: roundSummary.correct,
          total: roundSummary.total,
          topic: roundSummary.topic,
          details: {
            diagram_id: roundSummary.diagramId,
            kind: roundSummary.kind,
            best_streak: roundSummary.bestStreak,
            outcomes: roundSummary.outcomes,
          },
        });
        setSaveState('saved');
        onComplete?.(roundSummary, saved);
      } catch (err) {
        setSaveState('error');
        setSaveError(err instanceof Error ? err.message : 'Could not save quiz score.');
        onComplete?.(roundSummary, null);
      }
    },
    [onComplete, request]
  );

  const startDiagram = useCallback(
    (selected: CatalogDiagram, customTargets?: QuizTarget[]) => {
      clearAutoAdvance();
      const nextQuestions =
        customTargets && customTargets.length
          ? customTargets
          : buildQuizRound(selected, { count: roundSize });
      setDiagram(selected);
      setQuestions(nextQuestions);
      setIndex(0);
      setMisses(0);
      setStreak(0);
      setOutcomes([]);
      setLocked(false);
      setFeedback(null);
      setBanner(null);
      setSummary(null);
      setSaveState('idle');
      setSaveError('');
    },
    [clearAutoAdvance, roundSize]
  );

  const finishRound = useCallback(
    (finalOutcomes: QuestionOutcome[]) => {
      if (!diagram) return;
      clearAutoAdvance();
      const computed = computeRoundSummary(diagram, finalOutcomes);
      setSummary(computed);
      setLocked(false);
      setFeedback(null);
      setBanner(null);
      void persistSummary(computed);
    },
    [clearAutoAdvance, diagram, persistSummary]
  );

  const advance = useCallback(
    (nextOutcomes?: QuestionOutcome[]) => {
      clearAutoAdvance();
      const list = nextOutcomes ?? outcomes;
      if (index + 1 >= questions.length) {
        finishRound(list);
        return;
      }
      setIndex(i => i + 1);
      setMisses(0);
      setLocked(false);
      setFeedback(null);
      setBanner(null);
    },
    [clearAutoAdvance, finishRound, index, outcomes, questions.length]
  );

  const handlePartClick = useCallback(
    (partId: string, hitPartIds?: string[]) => {
      if (!diagram || !currentQuestion || summary) return;
      if (locked) {
        // After a reveal, clicking the highlighted structure conveniently advances to the next prompt.
        if (feedback?.status === 'reveal') {
          const check = checkPartClick(diagram, currentQuestion, partId, hitPartIds, misses);
          if (check.correct) advance();
        }
        return;
      }

      const result = checkPartClick(diagram, currentQuestion, partId, hitPartIds, misses);

      if (result.correct) {
        const nextOutcomes: QuestionOutcome[] = [
          ...outcomes,
          {
            targetId: currentQuestion.id,
            label: currentQuestion.label,
            correct: true,
            attempts: misses + 1,
            skipped: false,
            revealed: false,
          },
        ];
        setOutcomes(nextOutcomes);
        setStreak(s => s + 1);
        setLocked(true);
        setFeedback({
          partId: result.matchedPartId || partId,
          partIds: currentQuestion.acceptedIds,
          status: 'correct',
        });
        setBanner({
          status: 'correct',
          message: `Correct: ${currentQuestion.label}.`,
        });
        clearAutoAdvance();
        autoAdvanceRef.current = window.setTimeout(() => {
          advance(nextOutcomes);
        }, 1100);
        return;
      }

      setStreak(0);
      setMisses(result.misses);

      if (result.reveal) {
        const nextOutcomes: QuestionOutcome[] = [
          ...outcomes,
          {
            targetId: currentQuestion.id,
            label: currentQuestion.label,
            correct: false,
            attempts: result.misses,
            skipped: false,
            revealed: true,
          },
        ];
        setOutcomes(nextOutcomes);
        setLocked(true);
        setFeedback({
          partId: currentQuestion.acceptedIds[0] || currentQuestion.id,
          partIds: currentQuestion.acceptedIds,
          status: 'reveal',
        });
        setBanner({
          status: 'reveal',
          message: `That was ${result.clickedLabel}. The ${currentQuestion.label.toLowerCase()} is now highlighted. Click it or press Next to continue.`,
        });
      } else {
        const remaining = MAX_MISSES_BEFORE_REVEAL - result.misses;
        setFeedback({
          partId,
          status: 'wrong',
        });
        setBanner({
          status: 'wrong',
          message: `Not quite: that was ${result.clickedLabel}. Try again (${remaining} ${remaining === 1 ? 'try' : 'tries'} left).`,
        });
      }
    },
    [advance, clearAutoAdvance, currentQuestion, diagram, feedback?.status, locked, misses, outcomes, summary]
  );

  const handleSkip = useCallback(() => {
    if (!currentQuestion || summary) return;
    if (locked) {
      advance();
      return;
    }
    const nextOutcomes: QuestionOutcome[] = [
      ...outcomes,
      {
        targetId: currentQuestion.id,
        label: currentQuestion.label,
        correct: false,
        attempts: misses,
        skipped: true,
        revealed: true,
      },
    ];
    setOutcomes(nextOutcomes);
    setStreak(0);
    setLocked(true);
    setFeedback({
      partId: currentQuestion.acceptedIds[0] || currentQuestion.id,
      partIds: currentQuestion.acceptedIds,
      status: 'reveal',
    });
    setBanner({
      status: 'reveal',
      message: `Skipped. ${currentQuestion.label} is highlighted on the diagram.`,
    });
  }, [advance, currentQuestion, locked, misses, outcomes, summary]);

  const handleRetryMissed = useCallback(() => {
    if (!diagram || !summary) return;
    const missedIds = new Set(summary.outcomes.filter(o => !o.correct).map(o => o.targetId));
    const missedTargets = questions.filter(q => missedIds.has(q.id));
    startDiagram(diagram, missedTargets.length ? missedTargets : undefined);
  }, [diagram, questions, startDiagram, summary]);

  const filteredDiagrams = useMemo(
    () => filterDiagrams(allDiagrams, { query, kind: kindFilter, organism }),
    [allDiagrams, kindFilter, organism, query]
  );

  const groupedDiagrams = useMemo(
    () => groupDiagramsBySystem(filteredDiagrams),
    [filteredDiagrams]
  );

  // ---------- Picker view ----------
  if (!diagram) {
    return (
      <div className="dq-root">
        <div className="dq-header">
          <div className="dq-title-block">
            <span className="eyebrow">CLICK THE STRUCTURE</span>
            <h2>Diagram Quiz</h2>
            <p className="dq-subtitle">
              Test your anatomy &amp; biology recall on interactive 3D models and 2D sections. Labels stay hidden while quizzing.
            </p>
          </div>
        </div>

        <div className="dq-filters">
          <div className="dq-filter-row">
            <input
              type="search"
              className="dq-search"
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Search diagrams (e.g. skeleton, heart, cell, leaf…)"
              aria-label="Search quizzable diagrams"
            />
            <div className="dq-pills" role="group" aria-label="Diagram dimension">
              {(
                [
                  ['all', 'All'],
                  ['model', '3D'],
                  ['section', '2D'],
                ] as const
              ).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  className="dq-pill"
                  aria-pressed={kindFilter === value}
                  onClick={() => setKindFilter(value)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="dq-filter-row">
            {!query.trim() && (
              <div className="dq-pills" role="tablist" aria-label="Organism">
                {ORGANISMS.map(org => {
                  const count =
                    org === 'All'
                      ? allDiagrams.length
                      : allDiagrams.filter(d => (d.organism || 'Human') === org).length;
                  return (
                    <button
                      key={org}
                      type="button"
                      role="tab"
                      className="dq-pill"
                      aria-selected={organism === org}
                      onClick={() => setOrganism(org)}
                    >
                      {org}
                      <span className="dq-pill-count">{count}</span>
                    </button>
                  );
                })}
              </div>
            )}

            <div className="dq-round-size">
              <span>Questions:</span>
              <div className="dq-pills" role="group" aria-label="Questions per round">
                {ROUND_SIZES.map(size => (
                  <button
                    key={size}
                    type="button"
                    className="dq-pill"
                    aria-pressed={roundSize === size}
                    onClick={() => setRoundSize(size)}
                  >
                    {size}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>

        <div className="dq-groups">
          {groupedDiagrams.map(({ group, items }) => (
            <section key={group} className="dq-group">
              <h3>{group}</h3>
              <div className="dq-grid">
                {items.map(item => (
                  <button
                    key={item.id}
                    type="button"
                    className={`dq-card${FEATURED_IDS.has(item.id) ? ' featured' : ''}`}
                    onClick={() => startDiagram(item)}
                  >
                    <div className="dq-card-top">
                      <span className="dq-kind-badge">
                        {item.kind === 'model' ? '3D' : item.section || '2D'}
                      </span>
                      <span className="dq-part-count">
                        {targetCounts.get(item.id) ?? item.parts.length} structures
                      </span>
                    </div>
                    <span className="dq-card-title">{item.title}</span>
                  </button>
                ))}
              </div>
            </section>
          ))}
          {!groupedDiagrams.length && (
            <p className="muted">No diagrams match “{query}”.</p>
          )}
        </div>
      </div>
    );
  }

  // ---------- Summary view ----------
  if (summary) {
    const missedCount = summary.total - summary.correct;
    return (
      <div className="dq-root">
        <div className="dq-topbar">
          <button
            type="button"
            className="dq-ghost-btn"
            onClick={() => {
              clearAutoAdvance();
              setDiagram(null);
              setSummary(null);
            }}
          >
            <i className="fas fa-arrow-left" aria-hidden="true" /> All diagrams
          </button>
          <div className="dq-diagram-meta">
            <span className="dq-kind-badge">
              {diagram.kind === 'model' ? '3D' : diagram.section || '2D'}
            </span>
            <strong>{diagram.title}</strong>
          </div>
        </div>

        <div className="dq-summary">
          <div className="dq-summary-hero">
            <div className="dq-score-ring" aria-label={`Score ${summary.percent}%`}>
              <strong>{summary.percent}%</strong>
              <span>
                {summary.correct}/{summary.total}
              </span>
            </div>
            <div className="dq-summary-copy">
              <span className="eyebrow">ROUND COMPLETE</span>
              <h3>
                {summary.percent >= 85
                  ? 'Strong anatomical recall!'
                  : summary.percent >= 60
                    ? 'Good progress. Keep practicing!'
                    : 'Review the missed structures and try again.'}
              </h3>
              <div className="dq-summary-meta">
                <span>Topic: {summary.topic}</span>
                <span>·</span>
                <span>Best streak: {summary.bestStreak}</span>
                {saveState === 'saving' && <span>· Saving to Progress…</span>}
                {saveState === 'saved' && (
                  <span className="dq-save-badge">
                    <i className="fas fa-check" aria-hidden="true" /> Saved to Progress
                  </span>
                )}
                {saveState === 'error' && (
                  <span className="dq-save-badge error" role="alert">
                    <i className="fas fa-exclamation-triangle" aria-hidden="true" /> {saveError}
                  </span>
                )}
              </div>
            </div>
          </div>

          <ul className="dq-outcome-list" aria-label="Question breakdown">
            {summary.outcomes.map((item, idx) => (
              <li
                key={`${item.targetId}-${idx}`}
                className={`dq-outcome-item ${item.correct ? 'correct' : 'wrong'}`}
              >
                <span className="dq-outcome-label">
                  <i
                    className={item.correct ? 'fas fa-check-circle' : 'fas fa-times-circle'}
                    aria-hidden="true"
                  />
                  <span>{item.label}</span>
                </span>
                <span className="dq-outcome-meta">
                  {item.correct
                    ? item.attempts === 1
                      ? '1st try'
                      : `${item.attempts} tries`
                    : item.skipped
                      ? 'Skipped'
                      : 'Revealed'}
                </span>
              </li>
            ))}
          </ul>

          <div className="dq-summary-actions">
            <button
              type="button"
              className="dq-primary-btn"
              onClick={() => startDiagram(diagram)}
            >
              <i className="fas fa-redo" aria-hidden="true" /> Retry diagram
            </button>
            {missedCount > 0 && (
              <button
                type="button"
                className="dq-ghost-btn"
                onClick={handleRetryMissed}
              >
                <i className="fas fa-bullseye" aria-hidden="true" /> Practice {missedCount} missed
              </button>
            )}
            {saveState === 'error' && (
              <button
                type="button"
                className="dq-ghost-btn"
                onClick={() => void persistSummary(summary)}
              >
                Retry save
              </button>
            )}
            <button
              type="button"
              className="dq-ghost-btn"
              onClick={() => {
                setDiagram(null);
                setSummary(null);
              }}
            >
              Choose another diagram
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ---------- Active quiz view ----------
  const correctSoFar = outcomes.filter(o => o.correct).length;
  const progressPct = questions.length
    ? Math.round(((index + (locked ? 1 : 0)) / questions.length) * 100)
    : 0;

  return (
    <div className="dq-root">
      <div className="dq-topbar">
        <button
          type="button"
          className="dq-ghost-btn"
          onClick={() => {
            clearAutoAdvance();
            setDiagram(null);
          }}
        >
          <i className="fas fa-arrow-left" aria-hidden="true" /> Diagrams
        </button>

        <div className="dq-diagram-meta">
          <span className="dq-kind-badge">
            {diagram.kind === 'model' ? '3D' : diagram.section || '2D'}
          </span>
          <strong>{diagram.title}</strong>
        </div>

        <div className="dq-stats">
          <span className="dq-stat-chip">
            Question {index + 1} / {questions.length}
          </span>
          <span className="dq-stat-chip">
            Score {correctSoFar}/{outcomes.length}
          </span>
          {streak > 0 && (
            <span className="dq-stat-chip streak">
              <i className="fas fa-fire" aria-hidden="true" /> {streak}
            </span>
          )}
        </div>
      </div>

      <div className="dq-progress-track" aria-hidden="true">
        <div className="dq-progress-fill" style={{ width: `${progressPct}%` }} />
      </div>

      {currentQuestion && (
        <div
          className={`dq-prompt-banner${banner ? ` is-${banner.status}` : ''}`}
          aria-live="polite"
        >
          <div className="dq-prompt-main">
            <span className="eyebrow">
              FIND THIS STRUCTURE
              <span className="dq-tries" title="Tries remaining before reveal">
                {Array.from({ length: MAX_MISSES_BEFORE_REVEAL }).map((_, i) => (
                  <span
                    key={i}
                    className={`dq-try-dot${i < misses ? ' used' : ''}`}
                  />
                ))}
              </span>
            </span>
            <p className="dq-prompt-text">{currentQuestion.prompt}</p>
            {banner ? (
              <p className={`dq-feedback-line ${banner.status}`}>
                <i
                  className={
                    banner.status === 'correct'
                      ? 'fas fa-check-circle'
                      : banner.status === 'wrong'
                        ? 'fas fa-times-circle'
                        : 'fas fa-lightbulb'
                  }
                  aria-hidden="true"
                />
                {banner.message}
              </p>
            ) : (
              <p className="dq-feedback-line">
                Click directly on the structure in the diagram below.
              </p>
            )}
          </div>

          <div className="dq-prompt-actions">
            {!locked ? (
              <button type="button" className="dq-ghost-btn" onClick={handleSkip}>
                Skip
              </button>
            ) : (
              <button type="button" className="dq-primary-btn" onClick={() => advance()}>
                {index + 1 >= questions.length ? 'Finish round' : 'Next'}{' '}
                <i className="fas fa-arrow-right" aria-hidden="true" />
              </button>
            )}
            <button
              type="button"
              className="dq-ghost-btn"
              onClick={() => startDiagram(diagram)}
              title="Restart this diagram quiz"
            >
              <i className="fas fa-redo" aria-hidden="true" /> Retry
            </button>
          </div>
        </div>
      )}

      <div className="dq-stage-wrap">
        <DiagramViewer
          key={diagram.id}
          id={diagram.id}
          quizMode
          onPartClick={handlePartClick}
          quizFeedback={feedback}
        />
      </div>
    </div>
  );
}

export default DiagramQuiz;
