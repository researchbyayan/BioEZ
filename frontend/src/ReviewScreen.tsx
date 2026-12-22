import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  computeQuizSummary,
  fsrsStateLabel,
  getDueCards,
  gradeMcqAnswer,
  isCardDue,
  previewCardIntervals,
  REVIEW_RATINGS,
  scheduleCard,
  type Flashcard,
  type FlashcardListResponse,
  type QuestionGradeResult,
  type QuizCompletionResult,
  type ReviewRating,
  type StudyQuiz,
} from './fsrsSchedule';
import './study.css';

export type StudyRequestFn = (command: string, payload?: unknown) => Promise<unknown>;

export interface StudyConversationOption {
  id: string;
  title: string;
}

export interface ReviewScreenProps {
  /** IPC/backend request adapter (defaults to window.bioez.request). */
  request?: StudyRequestFn;
  /** Currently open conversation so learners can generate directly from it. */
  activeConversationId?: string | null;
  activeConversationTitle?: string;
  /** Available conversations for "Generate from chat". */
  conversations?: StudyConversationOption[];
  /** Optional initial topic (e.g. when opened from Progress -> Practice topic). */
  initialTopic?: string;
  /** Initial sub-mode of the Review screen. */
  initialMode?: 'review' | 'quiz' | 'generate';
  /** Learner level sent to generation endpoints. */
  level?: 'school' | 'undergraduate' | 'graduate';
  /** Called after a flashcard review or quiz completion so Mastery/Progress updates. */
  onResultsChanged?: () => void;
  /** Optional close button handler when rendered inside a dialog or panel. */
}

const EXAMPLE_TOPICS = [
  'Cellular respiration',
  'DNA replication',
  'Enzyme kinetics',
  'Photosynthesis',
  'Mitosis & meiosis',
];

const RATING_LABELS: Record<ReviewRating, string> = {
  again: 'Again',
  hard: 'Hard',
  good: 'Good',
  easy: 'Easy',
};

const OPTION_LETTERS = ['A', 'B', 'C', 'D', 'E', 'F'];

function extractError(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) return err.message.trim();
  if (typeof err === 'string' && err.trim()) return err.trim();
  return fallback;
}

function defaultStudyRequest(command: string, payload?: unknown): Promise<unknown> {
  const bridge = (window as unknown as { bioez?: { request?: StudyRequestFn } }).bioez;
  if (!bridge?.request) {
    return Promise.reject(new Error('Desktop study service is unavailable.'));
  }
  return bridge.request(command, payload);
}

export function ReviewScreen({
  request,
  activeConversationId = null,
  activeConversationTitle = '',
  conversations = [],
  initialTopic = '',
  initialMode = 'review',
  level = 'undergraduate',
  onResultsChanged,
}: ReviewScreenProps) {
  const callApi = useCallback<StudyRequestFn>(
    (command, payload) => (request ? request(command, payload) : defaultStudyRequest(command, payload)),
    [request],
  );

  const [mode, setMode] = useState<'review' | 'quiz' | 'generate'>(initialMode);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Flashcards state
  const [cards, setCards] = useState<Flashcard[]>([]);
  const [selectedTopic, setSelectedTopic] = useState<string>(initialTopic || 'all');
  const [deckView, setDeckView] = useState<'due' | 'all'>('due');
  const [flipped, setFlipped] = useState(false);
  const [showHint, setShowHint] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [sessionReviewed, setSessionReviewed] = useState(0);

  // Manual flashcard form
  const [showManualForm, setShowManualForm] = useState(false);
  const [manualTopic, setManualTopic] = useState(initialTopic);
  const [manualFront, setManualFront] = useState('');
  const [manualBack, setManualBack] = useState('');
  const [manualHint, setManualHint] = useState('');

  // Quizzes state
  const [quizzes, setQuizzes] = useState<StudyQuiz[]>([]);
  const [activeQuiz, setActiveQuiz] = useState<StudyQuiz | null>(null);
  const [questionIndex, setQuestionIndex] = useState(0);
  const [mcqSelection, setMcqSelection] = useState<number | null>(null);
  const [shortAnswerText, setShortAnswerText] = useState('');
  const [gradingQuestion, setGradingQuestion] = useState(false);
  const [gradedByQuestion, setGradedByQuestion] = useState<Record<string, QuestionGradeResult>>({});
  const [completingQuiz, setCompletingQuiz] = useState(false);
  const [completionSummary, setCompletionSummary] = useState<QuizCompletionResult | null>(null);

  // Generator state
  const [genKind, setGenKind] = useState<'flashcards' | 'quiz'>('flashcards');
  const [genSource, setGenSource] = useState<'topic' | 'chat'>(
    activeConversationId && !initialTopic ? 'chat' : 'topic',
  );
  const [genTopic, setGenTopic] = useState(initialTopic);
  const [genConversationId, setGenConversationId] = useState<string>(
    activeConversationId || conversations[0]?.id || '',
  );
  const [genCount, setGenCount] = useState(6);
  const [genQuizTypes, setGenQuizTypes] = useState<'mixed' | 'mcq' | 'short_answer'>('mixed');
  const [generating, setGenerating] = useState(false);

  const loadStudyData = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [fcRes, qRes] = await Promise.all([
        callApi('listFlashcards', {}) as Promise<FlashcardListResponse | null>,
        callApi('listQuizzes', undefined) as Promise<{ quizzes?: StudyQuiz[] } | null>,
      ]);
      setCards(Array.isArray(fcRes?.cards) ? fcRes.cards : []);
      setQuizzes(Array.isArray(qRes?.quizzes) ? qRes.quizzes : []);
    } catch (err) {
      setError(extractError(err, 'Could not load study cards and quizzes.'));
    } finally {
      setLoading(false);
    }
  }, [callApi]);

  useEffect(() => {
    void loadStudyData();
  }, [loadStudyData]);

  useEffect(() => {
    if (initialTopic) {
      setGenTopic(initialTopic);
      setManualTopic(initialTopic);
      setSelectedTopic(initialTopic);
    }
  }, [initialTopic]);

  useEffect(() => {
    if (activeConversationId) {
      setGenConversationId(activeConversationId);
    }
  }, [activeConversationId]);

  const topics = useMemo(() => {
    const set = new Set<string>();
    for (const card of cards) {
      if (card.topic) set.add(card.topic);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [cards]);

  const filteredCards = useMemo(() => {
    if (selectedTopic === 'all') return cards;
    const needle = selectedTopic.toLowerCase();
    return cards.filter((c) => c.topic.toLowerCase() === needle);
  }, [cards, selectedTopic]);

  const dueCards = useMemo(() => getDueCards(filteredCards), [filteredCards]);
  const totalDueCount = useMemo(() => getDueCards(cards).length, [cards]);

  const currentCard = dueCards[0] ?? null;

  const currentPreviews = useMemo(() => {
    if (!currentCard) return null;
    return previewCardIntervals(currentCard.fsrs);
  }, [currentCard]);

  const handleRateCard = useCallback(
    async (rating: ReviewRating) => {
      if (!currentCard || reviewing) return;
      setReviewing(true);
      setError('');
      try {
        const scheduled = scheduleCard(currentCard.fsrs, rating, new Date());
        const response = (await callApi('reviewFlashcard', {
          id: currentCard.id,
          rating,
          fsrs: scheduled.state,
        })) as { card?: Flashcard };
        const updatedCard: Flashcard = response?.card ?? {
          ...currentCard,
          due: scheduled.due,
          fsrs: scheduled.state,
          reps: scheduled.state.reps,
          lapses: scheduled.state.lapses,
          state: scheduled.state.state,
          last_review: scheduled.state.last_review ?? null,
        };
        setCards((prev) => prev.map((c) => (c.id === updatedCard.id ? updatedCard : c)));
        setFlipped(false);
        setShowHint(false);
        setSessionReviewed((n) => n + 1);
        onResultsChanged?.();
      } catch (err) {
        setError(extractError(err, 'Could not save your flashcard rating.'));
      } finally {
        setReviewing(false);
      }
    },
    [callApi, currentCard, onResultsChanged, reviewing],
  );

  // Keyboard shortcuts during active flashcard review (Space to flip, 1-4 to rate)
  useEffect(() => {
    if (mode !== 'review' || deckView !== 'due' || !currentCard) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT')) {
        return;
      }
      if (event.code === 'Space') {
        event.preventDefault();
        setFlipped((v) => !v);
      } else if (flipped && !reviewing) {
        const index = ['1', '2', '3', '4'].indexOf(event.key);
        if (index >= 0) {
          event.preventDefault();
          void handleRateCard(REVIEW_RATINGS[index]);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [currentCard, deckView, flipped, handleRateCard, mode, reviewing]);

  const handleDeleteCard = async (cardId: string) => {
    setError('');
    try {
      await callApi('deleteFlashcard', cardId);
      setCards((prev) => prev.filter((c) => c.id !== cardId));
    } catch (err) {
      setError(extractError(err, 'Could not delete flashcard.'));
    }
  };

  const handleCreateManualCard = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!manualTopic.trim() || !manualFront.trim() || !manualBack.trim()) return;
    setError('');
    try {
      const res = (await callApi('createFlashcard', {
        topic: manualTopic.trim(),
        front: manualFront.trim(),
        back: manualBack.trim(),
        hint: manualHint.trim(),
      })) as { card?: Flashcard };
      if (res?.card) {
        setCards((prev) => [res.card as Flashcard, ...prev]);
        setSelectedTopic(res.card.topic);
      }
      setManualFront('');
      setManualBack('');
      setManualHint('');
      setShowManualForm(false);
      setDeckView('due');
      setMode('review');
    } catch (err) {
      setError(extractError(err, 'Could not create flashcard.'));
    }
  };

  // Quiz handlers
  const startQuiz = (quiz: StudyQuiz) => {
    setActiveQuiz(quiz);
    setQuestionIndex(0);
    setMcqSelection(null);
    setShortAnswerText('');
    setGradedByQuestion({});
    setCompletionSummary(null);
    setError('');
    setMode('quiz');
  };

  const activeQuestion = activeQuiz ? activeQuiz.questions[questionIndex] ?? null : null;
  const activeGrade = activeQuestion ? gradedByQuestion[activeQuestion.id] ?? null : null;

  const handleSelectMcq = async (index: number) => {
    if (!activeQuiz || !activeQuestion || activeQuestion.kind !== 'mcq' || activeGrade) return;
    setMcqSelection(index);
    setGradingQuestion(true);
    setError('');
    try {
      const result = (await callApi('gradeQuizQuestion', {
        id: activeQuiz.id,
        question_id: activeQuestion.id,
        selected_index: index,
      })) as QuestionGradeResult;
      setGradedByQuestion((prev) => ({ ...prev, [activeQuestion.id]: result }));
    } catch {
      // Client-side MCQ auto-grade fallback keeps quiz responsive even if IPC hiccups
      const fallback = gradeMcqAnswer(activeQuestion, index);
      setGradedByQuestion((prev) => ({ ...prev, [activeQuestion.id]: fallback }));
    } finally {
      setGradingQuestion(false);
    }
  };

  const handleGradeShortAnswer = async (selfGrade?: 'correct' | 'partial' | 'incorrect') => {
    if (!activeQuiz || !activeQuestion || activeQuestion.kind !== 'short_answer') return;
    if (!selfGrade && !shortAnswerText.trim()) return;
    setGradingQuestion(true);
    setError('');
    try {
      const result = (await callApi('gradeQuizQuestion', {
        id: activeQuiz.id,
        question_id: activeQuestion.id,
        answer: shortAnswerText.trim(),
        ...(selfGrade ? { self_grade: selfGrade } : {}),
      })) as QuestionGradeResult;
      setGradedByQuestion((prev) => ({ ...prev, [activeQuestion.id]: result }));
    } catch (err) {
      // Graceful fallback: reveal model answer + rubric so learner can self-rate
      setGradedByQuestion((prev) => ({
        ...prev,
        [activeQuestion.id]: {
          question_id: activeQuestion.id,
          kind: 'short_answer',
          correct: false,
          score: 0,
          answer: shortAnswerText.trim(),
          grading_failed: true,
          error: extractError(err, 'Automatic grading could not reach the model.'),
          feedback: 'Automatic grading failed. Compare your answer to the rubric below and rate yourself.',
          model_answer: activeQuestion.model_answer,
          rubric: activeQuestion.rubric,
          explanation: activeQuestion.explanation,
        },
      }));
    } finally {
      setGradingQuestion(false);
    }
  };

  const goToQuestion = (nextIndex: number) => {
    if (!activeQuiz) return;
    const clamped = Math.max(0, Math.min(nextIndex, activeQuiz.questions.length - 1));
    setQuestionIndex(clamped);
    const nextQ = activeQuiz.questions[clamped];
    const existing = nextQ ? gradedByQuestion[nextQ.id] : undefined;
    setMcqSelection(existing?.selected_index ?? null);
    setShortAnswerText(existing?.answer ?? '');
  };

  const handleCompleteQuiz = async () => {
    if (!activeQuiz || completingQuiz) return;
    setCompletingQuiz(true);
    setError('');
    try {
      const resultsPayload = activeQuiz.questions.map((q) => {
        const graded = gradedByQuestion[q.id];
        if (q.kind === 'mcq') {
          return {
            question_id: q.id,
            selected_index: graded?.selected_index,
            correct: graded?.correct ?? false,
            score: graded?.score ?? 0,
          };
        }
        return {
          question_id: q.id,
          answer: graded?.answer ?? '',
          correct: graded?.correct ?? false,
          score: graded?.score ?? 0,
        };
      });
      const summary = (await callApi('completeQuiz', {
        id: activeQuiz.id,
        results: resultsPayload,
      })) as QuizCompletionResult;
      setCompletionSummary(summary);
      setQuizzes((prev) =>
        prev.map((q) =>
          q.id === activeQuiz.id
            ? { ...q, last_score: summary.score, completed_at: new Date().toISOString() }
            : q,
        ),
      );
      onResultsChanged?.();
    } catch (err) {
      setError(extractError(err, 'Could not record quiz completion.'));
    } finally {
      setCompletingQuiz(false);
    }
  };

  const handleDeleteQuiz = async (quizId: string) => {
    setError('');
    try {
      await callApi('deleteQuiz', quizId);
      setQuizzes((prev) => prev.filter((q) => q.id !== quizId));
      if (activeQuiz?.id === quizId) {
        setActiveQuiz(null);
        setCompletionSummary(null);
      }
    } catch (err) {
      setError(extractError(err, 'Could not delete quiz.'));
    }
  };

  const handleGenerate = async (event: React.FormEvent) => {
    event.preventDefault();
    if (generating) return;
    const topicValue = genTopic.trim();
    const chatId = genSource === 'chat' ? genConversationId : '';
    if (genSource === 'topic' && !topicValue) {
      setError('Enter a biology topic first.');
      return;
    }
    if (genSource === 'chat' && !chatId) {
      setError('Choose a chat to generate from, or switch to Topic.');
      return;
    }

    setGenerating(true);
    setError('');
    try {
      if (genKind === 'flashcards') {
        const res = (await callApi('generateFlashcards', {
          topic: topicValue || undefined,
          conversation_id: chatId || undefined,
          count: genCount,
          level,
        })) as { topic: string; cards: Flashcard[] };
        const created = Array.isArray(res?.cards) ? res.cards : [];
        setCards((prev) => [...created, ...prev]);
        setSelectedTopic(res?.topic || 'all');
        setDeckView('due');
        setFlipped(false);
        setShowHint(false);
        setMode('review');
      } else {
        const res = (await callApi('generateQuiz', {
          topic: topicValue || undefined,
          conversation_id: chatId || undefined,
          count: genCount,
          question_types: genQuizTypes,
          level,
        })) as { quiz: StudyQuiz };
        if (res?.quiz) {
          setQuizzes((prev) => [res.quiz, ...prev]);
          startQuiz(res.quiz);
        }
      }
    } catch (err) {
      setError(extractError(err, 'Could not generate study items. Check your model & API key in Settings.'));
    } finally {
      setGenerating(false);
    }
  };

  const chatOptions: StudyConversationOption[] = useMemo(() => {
    const map = new Map<string, StudyConversationOption>();
    if (activeConversationId) {
      map.set(activeConversationId, {
        id: activeConversationId,
        title: activeConversationTitle || 'Current chat',
      });
    }
    for (const c of conversations) {
      if (!map.has(c.id)) map.set(c.id, c);
    }
    return Array.from(map.values());
  }, [activeConversationId, activeConversationTitle, conversations]);

  const answeredCount = activeQuiz
    ? activeQuiz.questions.filter((q) => {
        const g = gradedByQuestion[q.id];
        return g && !g.grading_failed;
      }).length
    : 0;

  return (
    <section className="study-review" aria-label="Study Review and Quizzes">
      <header className="study-review-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <div className="study-subtabs" role="tablist" aria-label="Study mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'review'}
              onClick={() => setMode('review')}
            >
              <i className="fas fa-layer-group" aria-hidden="true" />
              Flashcards
              <span className={`study-badge ${totalDueCount > 0 ? 'due' : ''}`}>
                {totalDueCount}
              </span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'quiz'}
              onClick={() => setMode('quiz')}
            >
              <i className="fas fa-clipboard-check" aria-hidden="true" />
              Quizzes
              <span className="study-badge">{quizzes.length}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'generate'}
              onClick={() => setMode('generate')}
            >
              <i className="fas fa-magic" aria-hidden="true" />
              Generate
            </button>
          </div>
        </div>
      </header>

      {error && (
        <div className="notice error" role="alert">
          {error}
        </div>
      )}

      {/* ---------------- FLASHCARDS REVIEW MODE ---------------- */}
      {mode === 'review' && (
        <div className="study-glass-panel">
          <div className="study-toolbar">
            <div className="study-topic-pills" role="group" aria-label="Filter by topic">
              <button
                type="button"
                className={`study-pill ${selectedTopic === 'all' ? 'active' : ''}`}
                onClick={() => {
                  setSelectedTopic('all');
                  setFlipped(false);
                  setShowHint(false);
                }}
              >
                All topics ({cards.length})
              </button>
              {topics.map((topic) => (
                <button
                  key={topic}
                  type="button"
                  className={`study-pill ${selectedTopic.toLowerCase() === topic.toLowerCase() ? 'active' : ''}`}
                  onClick={() => {
                    setSelectedTopic(topic);
                    setFlipped(false);
                    setShowHint(false);
                  }}
                >
                  {topic}
                </button>
              ))}
            </div>

            <div style={{ display: 'flex', gap: 6 }}>
              <button
                type="button"
                className={`study-pill ${deckView === 'due' ? 'active' : ''}`}
                onClick={() => setDeckView('due')}
              >
                Due ({dueCards.length})
              </button>
              <button
                type="button"
                className={`study-pill ${deckView === 'all' ? 'active' : ''}`}
                onClick={() => setDeckView('all')}
              >
                All ({filteredCards.length})
              </button>
            </div>
          </div>

          {loading ? (
            <div className="study-empty">
              <i className="fas fa-spinner fa-spin" aria-hidden="true" />
              <p>Loading your flashcard deck…</p>
            </div>
          ) : deckView === 'due' ? (
            currentCard && currentPreviews ? (
              <div style={{ marginTop: 18 }}>
                <div className="study-card-meta">
                  <div className="study-card-tags">
                    <span className="study-state-tag">{currentCard.topic}</span>
                    <span className="study-state-tag">{fsrsStateLabel(currentCard.state)}</span>
                    <span>
                      Reps: {currentCard.reps}
                      {currentCard.lapses > 0 ? ` · Lapses: ${currentCard.lapses}` : ''}
                    </span>
                  </div>
                  <span>
                    {dueCards.length} due{sessionReviewed > 0 ? ` · ${sessionReviewed} reviewed` : ''}
                  </span>
                </div>

                <div
                  className="study-flashcard"
                  role="button"
                  tabIndex={0}
                  aria-label={flipped ? 'Flashcard answer shown' : 'Flip flashcard to reveal answer'}
                  onClick={() => setFlipped((v) => !v)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      setFlipped((v) => !v);
                    }
                  }}
                >
                  <span className="study-flashcard-side">Prompt</span>
                  <div className="study-flashcard-text">{currentCard.front}</div>

                  {!flipped && showHint && currentCard.hint && (
                    <div className="study-hint-box">
                      <strong>Hint:</strong> {currentCard.hint}
                    </div>
                  )}

                  {flipped && (
                    <>
                      <div className="study-flashcard-divider" />
                      <span className="study-flashcard-side">Answer</span>
                      <div className="study-flashcard-answer">{currentCard.back}</div>
                    </>
                  )}
                </div>

                {!flipped ? (
                  <div className="study-card-actions">
                    <div>
                      {currentCard.hint && !showHint && (
                        <button
                          type="button"
                          className="study-ghost-btn"
                          onClick={() => setShowHint(true)}
                        >
                          <i className="far fa-lightbulb" aria-hidden="true" />
                          Show hint
                        </button>
                      )}
                    </div>
                    <button type="button" onClick={() => setFlipped(true)}>
                      <i className="fas fa-sync-alt" aria-hidden="true" />
                      Show answer
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="study-rating-grid" role="group" aria-label="Rate recall">
                      {REVIEW_RATINGS.map((rating, idx) => (
                        <button
                          key={rating}
                          type="button"
                          disabled={reviewing}
                          className={`study-rate-btn ${rating}`}
                          onClick={() => void handleRateCard(rating)}
                        >
                          <span>{RATING_LABELS[rating]}</span>
                          <small>
                            {currentPreviews[rating].intervalLabel} ({idx + 1})
                          </small>
                        </button>
                      ))}
                    </div>
                    <div className="study-kbd-hint">
                      Shortcut: Space to flip · 1 Again · 2 Hard · 3 Good · 4 Easy
                    </div>
                  </>
                )}
              </div>
            ) : (
              <div className="study-empty">
                <i className="fas fa-check-circle" aria-hidden="true" />
                <h3>{filteredCards.length === 0 ? 'No flashcards yet' : 'All caught up!'}</h3>
                <p>
                  {filteredCards.length === 0
                    ? 'Generate flashcards from any biology topic or your current conversation to start spaced-repetition review.'
                    : `Every card in ${selectedTopic === 'all' ? 'your deck' : selectedTopic} is scheduled for later.${
                        sessionReviewed > 0 ? ` You reviewed ${sessionReviewed} card${sessionReviewed === 1 ? '' : 's'} this session.` : ''
                      }`}
                </p>
                <div style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap', justifyContent: 'center' }}>
                  <button
                    type="button"
                    onClick={() => {
                      setGenKind('flashcards');
                      setMode('generate');
                    }}
                  >
                    <i className="fas fa-magic" aria-hidden="true" />
                    Generate flashcards
                  </button>
                  {filteredCards.length > 0 && (
                    <button
                      type="button"
                      className="study-ghost-btn"
                      onClick={() => setDeckView('all')}
                    >
                      Browse all cards
                    </button>
                  )}
                </div>
              </div>
            )
          ) : filteredCards.length === 0 ? (
            <div className="study-empty">
              <i className="fas fa-layer-group" aria-hidden="true" />
              <h3>No flashcards in this topic</h3>
              <button
                type="button"
                onClick={() => {
                  setGenKind('flashcards');
                  setMode('generate');
                }}
              >
                Generate flashcards
              </button>
            </div>
          ) : (
            <div className="study-deck-list">
              {filteredCards.map((card) => {
                const due = isCardDue(card);
                return (
                  <div key={card.id} className="study-deck-row">
                    <div className="study-deck-row-main">
                      <strong>{card.front}</strong>
                      <p>{card.back}</p>
                      <div className="study-deck-row-meta">
                        <span className="study-state-tag">{card.topic}</span>
                        <span className="study-state-tag">{fsrsStateLabel(card.state)}</span>
                        <span>
                          {due ? 'Due now' : `Due ${new Date(card.due).toLocaleDateString()}`}
                        </span>
                        <span>Reps: {card.reps}</span>
                      </div>
                    </div>
                    <button
                      type="button"
                      className="study-icon-danger"
                      aria-label="Delete flashcard"
                      onClick={() => void handleDeleteCard(card.id)}
                    >
                      <i className="fas fa-trash" aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ---------------- QUIZ MODE ---------------- */}
      {mode === 'quiz' && (
        <div className="study-glass-panel">
          {!activeQuiz ? (
            <>
              <div className="study-toolbar" style={{ marginBottom: 16 }}>
                <span className="eyebrow">Saved Practice Quizzes</span>
                <button
                  type="button"
                  onClick={() => {
                    setGenKind('quiz');
                    setMode('generate');
                  }}
                >
                  <i className="fas fa-plus" aria-hidden="true" />
                  New quiz
                </button>
              </div>

              {quizzes.length === 0 ? (
                <div className="study-empty">
                  <i className="fas fa-clipboard-list" aria-hidden="true" />
                  <h3>No quizzes yet</h3>
                  <p>
                    Generate a mixed multiple-choice and rubric-graded short-answer quiz from any biology topic or chat.
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setGenKind('quiz');
                      setMode('generate');
                    }}
                  >
                    <i className="fas fa-magic" aria-hidden="true" />
                    Generate a quiz
                  </button>
                </div>
              ) : (
                <div className="study-quiz-grid">
                  {quizzes.map((quiz) => (
                    <article key={quiz.id} className="study-quiz-card">
                      <div className="study-quiz-card-top">
                        <h3>{quiz.title}</h3>
                        <button
                          type="button"
                          className="study-icon-danger"
                          aria-label={`Delete ${quiz.title}`}
                          onClick={() => void handleDeleteQuiz(quiz.id)}
                        >
                          <i className="fas fa-trash" aria-hidden="true" />
                        </button>
                      </div>
                      <div className="study-quiz-card-meta">
                        <span className="study-state-tag">{quiz.topic}</span>
                        <span>{quiz.questions.length} questions</span>
                        {typeof quiz.last_score === 'number' && (
                          <span>Last: {Math.round(quiz.last_score * 100)}%</span>
                        )}
                      </div>
                      <div style={{ marginTop: 'auto', paddingTop: 6 }}>
                        <button type="button" onClick={() => startQuiz(quiz)} style={{ width: '100%' }}>
                          <i className="fas fa-play" aria-hidden="true" />
                          {quiz.completed_at ? 'Retake quiz' : 'Start quiz'}
                        </button>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </>
          ) : completionSummary ? (
            <div>
              <div className="study-card-meta">
                <span className="study-state-tag">{activeQuiz.topic}</span>
                <span>Quiz complete · Recorded to Progress</span>
              </div>
              <div className="study-summary-score">
                <strong>{Math.round(completionSummary.score * 100)}%</strong>
                <span>
                  {completionSummary.correct} of {completionSummary.total} correct
                </span>
              </div>

              <div className="study-deck-list">
                {activeQuiz.questions.map((q, idx) => {
                  const g = gradedByQuestion[q.id];
                  const cls = !g ? '' : g.correct ? 'correct' : g.score >= 0.4 ? 'partial' : 'wrong';
                  return (
                    <div key={q.id} className={`study-feedback-card ${cls}`} style={{ marginTop: 0 }}>
                      <div className="study-feedback-head">
                        <span>
                          Q{idx + 1} · {q.kind === 'mcq' ? 'Multiple Choice' : 'Short Answer'}
                        </span>
                        <span>{Math.round((g?.score ?? 0) * 100)}%</span>
                      </div>
                      <p style={{ color: '#f3edf8', fontWeight: 500 }}>{q.prompt}</p>
                      {g?.feedback && <p>{g.feedback}</p>}
                    </div>
                  );
                })}
              </div>

              <div className="study-card-actions" style={{ marginTop: 20 }}>
                <button
                  type="button"
                  className="study-ghost-btn"
                  onClick={() => {
                    setActiveQuiz(null);
                    setCompletionSummary(null);
                  }}
                >
                  <i className="fas fa-arrow-left" aria-hidden="true" />
                  All quizzes
                </button>
                <button type="button" onClick={() => startQuiz(activeQuiz)}>
                  <i className="fas fa-redo" aria-hidden="true" />
                  Retake quiz
                </button>
              </div>
            </div>
          ) : activeQuestion ? (
            <div>
              <div className="study-card-meta">
                <div className="study-card-tags">
                  <button
                    type="button"
                    className="study-ghost-btn"
                    onClick={() => setActiveQuiz(null)}
                  >
                    <i className="fas fa-arrow-left" aria-hidden="true" />
                    Quizzes
                  </button>
                  <span className="study-state-tag">{activeQuiz.topic}</span>
                  <span className="study-state-tag">
                    {activeQuestion.kind === 'mcq' ? 'Multiple Choice' : 'Short Answer (Rubric)'}
                  </span>
                </div>
                <span>
                  Question {questionIndex + 1} of {activeQuiz.questions.length}
                </span>
              </div>

              <div className="study-progress-bar" aria-hidden="true">
                <div
                  className="study-progress-fill"
                  style={{
                    width: `${Math.round(((questionIndex + 1) / activeQuiz.questions.length) * 100)}%`,
                  }}
                />
              </div>

              <div className="study-question-prompt">{activeQuestion.prompt}</div>

              {activeQuestion.kind === 'mcq' ? (
                <div className="study-mcq-options" role="radiogroup" aria-label="Answer choices">
                  {activeQuestion.options.map((option, idx) => {
                    const isSelected = (activeGrade?.selected_index ?? mcqSelection) === idx;
                    const isCorrectChoice = Boolean(activeGrade) && idx === activeQuestion.correct_index;
                    const isWrongChoice = Boolean(activeGrade) && isSelected && !activeGrade?.correct;
                    const cls = isCorrectChoice
                      ? 'correct'
                      : isWrongChoice
                        ? 'wrong'
                        : isSelected
                          ? 'selected'
                          : '';
                    return (
                      <button
                        key={idx}
                        type="button"
                        className={`study-mcq-option ${cls}`}
                        disabled={Boolean(activeGrade) || gradingQuestion}
                        onClick={() => void handleSelectMcq(idx)}
                      >
                        <span className="study-option-letter">{OPTION_LETTERS[idx] ?? idx + 1}</span>
                        <span>{option}</span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div>
                  <textarea
                    className="study-short-answer-input"
                    placeholder="Write your biological explanation here (1–4 sentences)…"
                    value={shortAnswerText}
                    disabled={Boolean(activeGrade && !activeGrade.grading_failed) || gradingQuestion}
                    onChange={(e) => setShortAnswerText(e.target.value)}
                  />
                  {(!activeGrade || activeGrade.grading_failed) && (
                    <div className="study-card-actions" style={{ marginTop: 12 }}>
                      <span style={{ fontSize: 11.5, color: '#9f93ab' }}>
                        Graded against {activeQuestion.rubric.length} rubric{' '}
                        {activeQuestion.rubric.length === 1 ? 'criterion' : 'criteria'}
                      </span>
                      <button
                        type="button"
                        disabled={gradingQuestion || !shortAnswerText.trim()}
                        onClick={() => void handleGradeShortAnswer()}
                      >
                        <i
                          className={gradingQuestion ? 'fas fa-spinner fa-spin' : 'fas fa-check'}
                          aria-hidden="true"
                        />
                        {gradingQuestion ? 'Grading against rubric…' : 'Check answer'}
                      </button>
                    </div>
                  )}
                </div>
              )}

              {activeGrade && (
                <div
                  className={`study-feedback-card ${
                    activeGrade.grading_failed
                      ? 'partial'
                      : activeGrade.correct
                        ? 'correct'
                        : activeGrade.score >= 0.4
                          ? 'partial'
                          : 'wrong'
                  }`}
                >
                  <div className="study-feedback-head">
                    <span>
                      {activeGrade.grading_failed
                        ? 'Model grading unavailable. Rate yourself'
                        : activeGrade.correct
                          ? 'Correct'
                          : activeGrade.score >= 0.4
                            ? 'Partially correct'
                            : 'Needs review'}
                    </span>
                    {!activeGrade.grading_failed && (
                      <span>{Math.round(activeGrade.score * 100)}%</span>
                    )}
                  </div>
                  <p>{activeGrade.feedback}</p>

                  {activeQuestion.kind === 'short_answer' && (
                    <>
                      {activeGrade.rubric_breakdown && activeGrade.rubric_breakdown.length > 0 ? (
                        <ul className="study-rubric-list">
                          {activeGrade.rubric_breakdown.map((item, idx) => (
                            <li key={idx} className={item.met ? 'met' : 'missed'}>
                              <i
                                className={item.met ? 'fas fa-check-circle' : 'fas fa-times-circle'}
                                aria-hidden="true"
                              />
                              <span>
                                <strong>{item.criterion}</strong>
                                {item.note ? `: ${item.note}` : ''}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        activeQuestion.rubric.length > 0 && (
                          <ul className="study-rubric-list">
                            {activeQuestion.rubric.map((criterion, idx) => {
                              const met = activeGrade.matched_criteria?.includes(criterion);
                              const missed = activeGrade.missed_criteria?.includes(criterion);
                              return (
                                <li key={idx} className={met ? 'met' : missed ? 'missed' : ''}>
                                  <i
                                    className={
                                      met
                                        ? 'fas fa-check-circle'
                                        : missed
                                          ? 'fas fa-times-circle'
                                          : 'far fa-circle'
                                    }
                                    aria-hidden="true"
                                  />
                                  <span>{criterion}</span>
                                </li>
                              );
                            })}
                          </ul>
                        )
                      )}

                      <p style={{ marginTop: 10 }}>
                        <strong>Model answer:</strong> {activeQuestion.model_answer}
                      </p>

                      {activeGrade.grading_failed && (
                        <div className="study-self-grade">
                          <span style={{ fontSize: 12, color: '#e2d5ee' }}>
                            How closely did your answer match the rubric?
                          </span>
                          <div className="study-self-grade-buttons">
                            <button
                              type="button"
                              className="study-rate-btn easy"
                              style={{ minHeight: 36, padding: '6px 12px' }}
                              onClick={() => void handleGradeShortAnswer('correct')}
                            >
                              Got it (100%)
                            </button>
                            <button
                              type="button"
                              className="study-rate-btn hard"
                              style={{ minHeight: 36, padding: '6px 12px' }}
                              onClick={() => void handleGradeShortAnswer('partial')}
                            >
                              Partially (50%)
                            </button>
                            <button
                              type="button"
                              className="study-rate-btn again"
                              style={{ minHeight: 36, padding: '6px 12px' }}
                              onClick={() => void handleGradeShortAnswer('incorrect')}
                            >
                              Missed (0%)
                            </button>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}

              <div className="study-card-actions" style={{ marginTop: 18 }}>
                <button
                  type="button"
                  className="study-ghost-btn"
                  disabled={questionIndex === 0}
                  onClick={() => goToQuestion(questionIndex - 1)}
                >
                  <i className="fas fa-chevron-left" aria-hidden="true" />
                  Previous
                </button>

                <span style={{ fontSize: 12, color: '#9c90a8' }}>
                  {answeredCount} of {activeQuiz.questions.length} graded (
                  {computeQuizSummary(Object.values(gradedByQuestion).filter((g) => !g.grading_failed)).percent}%)
                </span>

                {questionIndex < activeQuiz.questions.length - 1 ? (
                  <button type="button" onClick={() => goToQuestion(questionIndex + 1)}>
                    Next
                    <i className="fas fa-chevron-right" aria-hidden="true" />
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={completingQuiz || answeredCount === 0}
                    onClick={() => void handleCompleteQuiz()}
                  >
                    <i
                      className={completingQuiz ? 'fas fa-spinner fa-spin' : 'fas fa-flag-checkered'}
                      aria-hidden="true"
                    />
                    {completingQuiz ? 'Saving results…' : 'Finish & Save Score'}
                  </button>
                )}
              </div>
            </div>
          ) : null}
        </div>
      )}

      {/* ---------------- GENERATE FROM CHAT OR TOPIC ---------------- */}
      {mode === 'generate' && (
        <div className="study-glass-panel">
          <form className="study-form" onSubmit={(e) => void handleGenerate(e)}>
            <div className="study-field">
              <label>What do you want to create?</label>
              <div className="study-choice-row" role="radiogroup" aria-label="Study material type">
                <button
                  type="button"
                  className={`study-pill ${genKind === 'flashcards' ? 'active' : ''}`}
                  onClick={() => {
                    setGenKind('flashcards');
                    setGenCount(6);
                  }}
                >
                  <i className="fas fa-layer-group" aria-hidden="true" />
                  Flashcards
                </button>
                <button
                  type="button"
                  className={`study-pill ${genKind === 'quiz' ? 'active' : ''}`}
                  onClick={() => {
                    setGenKind('quiz');
                    setGenCount(5);
                  }}
                >
                  <i className="fas fa-clipboard-check" aria-hidden="true" />
                  Quiz
                </button>
              </div>
            </div>

            <div className="study-field">
              <label>Source</label>
              <div className="study-choice-row" role="radiogroup" aria-label="Generation source">
                <button
                  type="button"
                  className={`study-pill ${genSource === 'topic' ? 'active' : ''}`}
                  onClick={() => setGenSource('topic')}
                >
                  <i className="fas fa-tag" aria-hidden="true" />
                  From a biology topic
                </button>
                <button
                  type="button"
                  className={`study-pill ${genSource === 'chat' ? 'active' : ''}`}
                  disabled={chatOptions.length === 0}
                  onClick={() => setGenSource('chat')}
                >
                  <i className="fas fa-comments" aria-hidden="true" />
                  From a chat{activeConversationId ? ' (current available)' : ''}
                </button>
              </div>
            </div>

            {genSource === 'topic' ? (
              <div className="study-field">
                <label htmlFor="study-topic-input">Biology topic</label>
                <input
                  id="study-topic-input"
                  className="study-input"
                  type="text"
                  maxLength={120}
                  placeholder="e.g. Oxidative phosphorylation, Lac operon, Renal filtration…"
                  value={genTopic}
                  onChange={(e) => setGenTopic(e.target.value)}
                />
                <div className="study-topic-pills" style={{ marginTop: 4 }}>
                  {EXAMPLE_TOPICS.map((sample) => (
                    <button
                      key={sample}
                      type="button"
                      className="study-pill"
                      onClick={() => setGenTopic(sample)}
                    >
                      {sample}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="study-form-row">
                <div className="study-field">
                  <label htmlFor="study-chat-select">Conversation</label>
                  <select
                    id="study-chat-select"
                    value={genConversationId}
                    onChange={(e) => setGenConversationId(e.target.value)}
                  >
                    {chatOptions.map((chat) => (
                      <option key={chat.id} value={chat.id}>
                        {chat.id === activeConversationId ? `Current: ${chat.title}` : chat.title}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="study-field">
                  <label htmlFor="study-chat-topic">Topic label (optional)</label>
                  <input
                    id="study-chat-topic"
                    className="study-input"
                    type="text"
                    maxLength={120}
                    placeholder="Defaults to chat title"
                    value={genTopic}
                    onChange={(e) => setGenTopic(e.target.value)}
                  />
                </div>
              </div>
            )}

            <div className="study-form-row">
              <div className="study-field">
                <label htmlFor="study-count-select">
                  Number of {genKind === 'flashcards' ? 'cards' : 'questions'}
                </label>
                <select
                  id="study-count-select"
                  value={genCount}
                  onChange={(e) => setGenCount(Number(e.target.value))}
                >
                  {[3, 5, 6, 8, 10].map((n) => (
                    <option key={n} value={n}>
                      {n} {genKind === 'flashcards' ? 'flashcards' : 'questions'}
                    </option>
                  ))}
                </select>
              </div>

              {genKind === 'quiz' && (
                <div className="study-field">
                  <label htmlFor="study-qtype-select">Question types</label>
                  <select
                    id="study-qtype-select"
                    value={genQuizTypes}
                    onChange={(e) =>
                      setGenQuizTypes(e.target.value as 'mixed' | 'mcq' | 'short_answer')
                    }
                  >
                    <option value="mixed">Mixed (MCQ + Short Answer)</option>
                    <option value="mcq">Multiple Choice only</option>
                    <option value="short_answer">Short Answer (Rubric) only</option>
                  </select>
                </div>
              )}
            </div>

            <div className="study-card-actions">
              <button
                type="button"
                className="study-ghost-btn"
                onClick={() => setShowManualForm((v) => !v)}
              >
                <i className="fas fa-pen" aria-hidden="true" />
                {showManualForm ? 'Hide manual card' : 'Add flashcard manually'}
              </button>

              <button type="submit" disabled={generating}>
                <i
                  className={generating ? 'fas fa-spinner fa-spin' : 'fas fa-magic'}
                  aria-hidden="true"
                />
                {generating
                  ? `Generating ${genKind}…`
                  : genKind === 'flashcards'
                    ? 'Generate Flashcards'
                    : 'Generate Quiz'}
              </button>
            </div>
          </form>

          {showManualForm && (
            <form
              className="study-form"
              style={{ marginTop: 22, paddingTop: 18, borderTop: '1px solid #ffffff16' }}
              onSubmit={(e) => void handleCreateManualCard(e)}
            >
              <span className="eyebrow">Create a custom flashcard</span>
              <div className="study-form-row">
                <div className="study-field">
                  <label htmlFor="manual-topic">Topic</label>
                  <input
                    id="manual-topic"
                    className="study-input"
                    required
                    value={manualTopic}
                    onChange={(e) => setManualTopic(e.target.value)}
                    placeholder="e.g. Genetics"
                  />
                </div>
                <div className="study-field">
                  <label htmlFor="manual-hint">Hint (optional)</label>
                  <input
                    id="manual-hint"
                    className="study-input"
                    value={manualHint}
                    onChange={(e) => setManualHint(e.target.value)}
                    placeholder="Short memory cue"
                  />
                </div>
              </div>
              <div className="study-field">
                <label htmlFor="manual-front">Front (Prompt)</label>
                <input
                  id="manual-front"
                  className="study-input"
                  required
                  value={manualFront}
                  onChange={(e) => setManualFront(e.target.value)}
                  placeholder="Question or concept"
                />
              </div>
              <div className="study-field">
                <label htmlFor="manual-back">Back (Answer)</label>
                <textarea
                  id="manual-back"
                  className="study-short-answer-input"
                  style={{ minHeight: 74 }}
                  required
                  value={manualBack}
                  onChange={(e) => setManualBack(e.target.value)}
                  placeholder="Concise, accurate explanation"
                />
              </div>
              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                <button type="submit">Save flashcard</button>
              </div>
            </form>
          )}
        </div>
      )}
    </section>
  );
}

export default ReviewScreen;
