import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { errorMessage } from './errors';
import {
  EMPTY_MASTERY_SUMMARY,
  QUIZ_SOURCES,
  filterMasteryBySource,
  formatPercent,
  formatRelativeDate,
  isQuizSource,
  normalizeMasterySummary,
  preferredPracticeSource,
  sortMasteryTopics,
  sourceLabel,
  type MasterySortKey,
  type MasterySummary,
  type QuizSource,
  type SourceBreakdown,
} from './mastery';
import './mastery.css';

interface MasteryBridge {
  request: (command: string, payload?: unknown) => Promise<unknown>;
}

function getMasteryBridge(): MasteryBridge | null {
  const bridge = (window as unknown as { bioez?: MasteryBridge }).bioez;
  return bridge && typeof bridge.request === 'function' ? bridge : null;
}

export interface ProgressPageProps {
  /** Optional preloaded mastery summary. When omitted, fetches via loadMastery or window.bioez.request('getMastery'). */
  data?: MasterySummary | null;
  /** Optional custom loader overriding the default IPC call. */
  loadMastery?: () => Promise<MasterySummary>;
  /** Optional custom reset callback overriding window.bioez.request('clearMastery'). */
  onClearHistory?: () => Promise<void>;
  /** Quick action callback when the learner chooses to practice a topic (or start from empty state). */
  onPracticeTopic?: (topic: string, source?: string) => void;
  /** Optional close button handler when shown standalone outside a tab container. */
  onClose?: () => void;
  /** Bump to force a reload (for example after finishing a quiz or switching tabs). */
  revision?: number | string;
}

export default function ProgressPage({
  data,
  loadMastery,
  onClearHistory,
  onPracticeTopic,
  onClose,
  revision,
}: ProgressPageProps) {
  const [summary, setSummary] = useState<MasterySummary>(() =>
    data ? normalizeMasterySummary(data) : EMPTY_MASTERY_SUMMARY,
  );
  const [loading, setLoading] = useState<boolean>(data === undefined);
  const [error, setError] = useState<string>('');
  const [sourceFilter, setSourceFilter] = useState<QuizSource | 'all'>('all');
  const [sortBy, setSortBy] = useState<MasterySortKey>('needs_focus');
  const [confirmReset, setConfirmReset] = useState<boolean>(false);
  const [resetting, setResetting] = useState<boolean>(false);
  const mountedRef = useRef<boolean>(true);
  const requestIdRef = useRef<number>(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const fetchProgress = useCallback(async () => {
    const reqId = ++requestIdRef.current;
    if (data !== undefined) {
      setSummary(data ? normalizeMasterySummary(data) : EMPTY_MASTERY_SUMMARY);
      setLoading(false);
      setError('');
      return;
    }
    setLoading(true);
    setError('');
    try {
      let result: unknown;
      if (loadMastery) {
        result = await loadMastery();
      } else {
        const bridge = getMasteryBridge();
        if (!bridge) {
          if (mountedRef.current && reqId === requestIdRef.current) {
            setSummary(EMPTY_MASTERY_SUMMARY);
            setLoading(false);
          }
          return;
        }
        result = await bridge.request('getMastery');
      }
      if (mountedRef.current && reqId === requestIdRef.current) {
        setSummary(normalizeMasterySummary(result));
      }
    } catch (err) {
      if (mountedRef.current && reqId === requestIdRef.current) {
        setError(errorMessage(err));
      }
    } finally {
      if (mountedRef.current && reqId === requestIdRef.current) {
        setLoading(false);
      }
    }
  }, [data, loadMastery]);

  useEffect(() => {
    void fetchProgress();
  }, [fetchProgress, revision]);

  const filtered = useMemo(
    () => filterMasteryBySource(summary, sourceFilter),
    [summary, sourceFilter],
  );

  const sortedTopics = useMemo(
    () => sortMasteryTopics(filtered.topics, sortBy),
    [filtered.topics, sortBy],
  );

  const hasAnyHistory = summary.overall.attempts > 0;
  const hasVisibleTopics = sortedTopics.length > 0;

  async function handleReset() {
    setResetting(true);
    setError('');
    try {
      if (onClearHistory) {
        await onClearHistory();
      } else {
        const bridge = getMasteryBridge();
        if (bridge) {
          await bridge.request('clearMastery');
        }
      }
      setConfirmReset(false);
      setSummary(EMPTY_MASTERY_SUMMARY);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setResetting(false);
    }
  }

  return (
    <section className="progress-page" aria-label="Study progress and mastery">
      <header className="progress-header">
        <div className="progress-heading">
          <span className="eyebrow">Mastery</span>
          <h2>Topic Progress</h2>
          <p className="progress-subtitle">
            Recent quizzes weigh more. Topics show &ldquo;Just started&rdquo; until you answer at least 3 questions.
          </p>
        </div>
        <div className="progress-header-actions">
          {hasAnyHistory && (
            <button
              type="button"
              className="progress-ghost-btn progress-danger-btn"
              onClick={() => setConfirmReset((open) => !open)}
              disabled={resetting}
              title="Clear saved quiz progress"
            >
              <i className="fas fa-trash-alt" aria-hidden="true" />
              <span>Reset</span>
            </button>
          )}
          {onClose && (
            <button
              type="button"
              className="progress-ghost-btn"
              onClick={onClose}
              aria-label="Close progress"
            >
              <i className="fas fa-times" aria-hidden="true" />
            </button>
          )}
        </div>
      </header>

      {confirmReset && (
        <div className="progress-confirm-bar" role="alert">
          <span>Clear all recorded quiz and flashcard progress for this account?</span>
          <div className="progress-confirm-actions">
            <button
              type="button"
              className="progress-ghost-btn"
              onClick={() => setConfirmReset(false)}
              disabled={resetting}
            >
              Cancel
            </button>
            <button
              type="button"
              className="progress-ghost-btn progress-danger-btn"
              onClick={() => void handleReset()}
              disabled={resetting}
            >
              {resetting ? 'Clearing…' : 'Clear progress'}
            </button>
          </div>
        </div>
      )}

      {error && (
        <p className="notice error" role="alert">
          {error}
        </p>
      )}

      {loading ? (
        <p className="muted" role="status">
          Loading mastery progress…
        </p>
      ) : !hasAnyHistory ? (
        <div className="progress-empty">
          <div className="progress-empty-icon" aria-hidden="true">
            <i className="fas fa-chart-line" />
          </div>
          <h3>No study progress yet</h3>
          <p>
            Complete flashcards, quizzes, or click-the-structure diagram challenges to track your mastery by biology
            topic.
          </p>
          {onPracticeTopic && (
            <div className="progress-empty-actions">
              <button
                type="button"
                className="progress-practice-btn"
                onClick={() => onPracticeTopic('', 'quiz')}
              >
                <i className="fas fa-layer-group" aria-hidden="true" />
                <span>Start practicing</span>
              </button>
              <button
                type="button"
                className="progress-ghost-btn"
                onClick={() => onPracticeTopic('', 'diagram_quiz')}
              >
                <i className="fas fa-cubes" aria-hidden="true" />
                <span>Try a diagram quiz</span>
              </button>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="progress-stats" aria-label="Overall mastery summary">
            <div className="progress-stat-card highlight">
              <span className="progress-stat-label">Overall mastery</span>
              <span className="progress-stat-value">{formatPercent(filtered.overall.mastery)}</span>
              <span className="progress-stat-meta">{filtered.overall.tier_label}</span>
            </div>
            <div className="progress-stat-card">
              <span className="progress-stat-label">Topics</span>
              <span className="progress-stat-value">{filtered.overall.topics_count}</span>
              <span className="progress-stat-meta">
                {filtered.overall.mastered_count} mastered
              </span>
            </div>
            <div className="progress-stat-card">
              <span className="progress-stat-label">Accuracy</span>
              <span className="progress-stat-value">{formatPercent(filtered.overall.accuracy)}</span>
              <span className="progress-stat-meta">
                {filtered.overall.total_correct} / {filtered.overall.total_questions} right
              </span>
            </div>
            <div className="progress-stat-card">
              <span className="progress-stat-label">Sessions</span>
              <span className="progress-stat-value">{filtered.overall.attempts}</span>
              <span className="progress-stat-meta">
                {formatRelativeDate(filtered.overall.last_practiced)}
              </span>
            </div>
          </div>

          <div className="progress-toolbar">
            <div className="progress-filter-tabs" role="group" aria-label="Filter by activity type">
              <button
                type="button"
                className="progress-filter-tab"
                aria-pressed={sourceFilter === 'all'}
                onClick={() => setSourceFilter('all')}
              >
                All
              </button>
              {QUIZ_SOURCES.map((src) => (
                <button
                  key={src}
                  type="button"
                  className="progress-filter-tab"
                  aria-pressed={sourceFilter === src}
                  onClick={() => setSourceFilter(src)}
                >
                  {sourceLabel(src)}
                </button>
              ))}
            </div>

            <label className="progress-sort">
              <span>Sort</span>
              <select
                aria-label="Sort topics"
                value={sortBy}
                onChange={(event) => setSortBy(event.target.value as MasterySortKey)}
              >
                <option value="needs_focus">Needs focus</option>
                <option value="highest">Highest mastery</option>
                <option value="recent">Recently practiced</option>
                <option value="name">Topic name</option>
              </select>
            </label>
          </div>

          <div className="progress-section">
            <div className="progress-section-head">
              <h3>Mastery by topic</h3>
              <span>
                {sortedTopics.length} {sortedTopics.length === 1 ? 'topic' : 'topics'}
              </span>
            </div>

            {!hasVisibleTopics ? (
              <p className="muted">No {sourceLabel(sourceFilter).toLowerCase()} results recorded yet.</p>
            ) : (
              <div className="progress-topic-grid">
                {sortedTopics.map((topic) => {
                  const sourceEntries = Object.entries(topic.sources).filter(
                    (entry): entry is [QuizSource, SourceBreakdown] =>
                      isQuizSource(entry[0]) && Boolean(entry[1]),
                  );
                  const recommendedSource = preferredPracticeSource(topic, sourceFilter);
                  return (
                    <article key={topic.key} className="progress-topic-card">
                      <div className="progress-topic-top">
                        <h4 className="progress-topic-title">{topic.topic}</h4>
                        <span className={`progress-tier-badge tier-${topic.tier}`}>{topic.tier_label}</span>
                      </div>

                      <div className="progress-meter-row">
                        <div
                          className="progress-bar-track"
                          role="progressbar"
                          aria-label={`${topic.topic} mastery`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={Math.round(topic.mastery)}
                        >
                          <div
                            className={`progress-bar-fill tier-${topic.tier}`}
                            style={{ width: `${Math.min(100, Math.max(0, topic.mastery))}%` }}
                          />
                        </div>
                        <span className="progress-score-num">{formatPercent(topic.mastery)}</span>
                      </div>

                      <div className="progress-topic-meta">
                        <span>
                          <i className="fas fa-bullseye" aria-hidden="true" />
                          {formatPercent(topic.accuracy)} accuracy
                        </span>
                        <span>
                          <i className="fas fa-check-double" aria-hidden="true" />
                          {topic.total_correct}/{topic.total_questions} answers
                        </span>
                        <span>
                          <i className="fas fa-redo" aria-hidden="true" />
                          {topic.attempts} {topic.attempts === 1 ? 'session' : 'sessions'}
                        </span>
                      </div>

                      {sourceEntries.length > 0 && (
                        <div className="progress-source-chips" aria-label="Breakdown by source">
                          {sourceEntries.map(([src, breakdown]) => (
                            <span key={src} className="progress-source-chip">
                              {sourceLabel(src)} · {formatPercent(breakdown.accuracy)}
                            </span>
                          ))}
                        </div>
                      )}

                      <div className="progress-topic-footer">
                        <span className="progress-topic-date">
                          {formatRelativeDate(topic.last_practiced)}
                        </span>
                        {onPracticeTopic && (
                          <button
                            type="button"
                            className="progress-practice-btn"
                            onClick={() => onPracticeTopic(topic.topic, recommendedSource)}
                          >
                            <i className="fas fa-play" aria-hidden="true" />
                            <span>Practice topic</span>
                          </button>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>

          {filtered.recent.length > 0 && (
            <div className="progress-section">
              <div className="progress-section-head">
                <h3>Recent activity</h3>
                <span>Latest {filtered.recent.length}</span>
              </div>
              <div className="progress-history-list">
                {filtered.recent.map((item) => (
                  <div key={item.id} className="progress-history-row">
                    <div className="progress-history-main">
                      <span className="progress-source-pill">{sourceLabel(item.source)}</span>
                      <span className="progress-history-topic" title={item.topic}>
                        {item.topic}
                      </span>
                    </div>
                    <div className="progress-history-right">
                      <span className="progress-history-score">
                        {item.correct}/{item.total} ({formatPercent(item.percent)})
                      </span>
                      <span>{formatRelativeDate(item.created)}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
