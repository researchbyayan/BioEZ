import { describe, expect, it } from 'vitest';
import {
  buildQuizRound,
  buildQuizTargets,
  checkPartClick,
  computeRoundSummary,
  filterDiagrams,
  formatClickPrompt,
  getQuizzableDiagrams,
  groupDiagramsBySystem,
  isReferencePart,
  parseBilateralPart,
} from './diagramQuizCore';

describe('diagramQuiz catalog & filtering', () => {
  const diagrams = getQuizzableDiagrams();

  it('loads both 3D models and 2D sections from shared/diagrams.json and excludes hidden or 1-part diagrams', () => {
    const ids = new Set(diagrams.map(d => d.id));
    expect(diagrams.some(d => d.kind === 'model')).toBe(true);
    expect(diagrams.some(d => d.kind === 'section')).toBe(true);
    expect(ids.has('human-skeleton')).toBe(true);
    expect(ids.has('animal-cell')).toBe(true);
    expect(ids.has('ls-heart')).toBe(true);
    expect(ids.has('ts-dicot-stem')).toBe(true);
    expect(ids.has('human-heart')).toBe(false);
    expect(ids.has('organ-thymus')).toBe(false);
    expect(ids.has('organ-ovary')).toBe(false);
  });

  it('skips the skeleton reference part in human-muscles while keeping human-body skeleton', () => {
    const muscles = diagrams.find(d => d.id === 'human-muscles')!;
    const body = diagrams.find(d => d.id === 'human-body')!;

    expect(muscles.parts.some(p => p.id === 'skeleton')).toBe(false);
    expect(body.parts.some(p => p.id === 'skeleton')).toBe(true);
    expect(isReferencePart({ id: 'skeleton', label: 'Skeleton (for reference)' })).toBe(true);
    expect(isReferencePart({ id: 'skeleton', label: 'Skeleton' })).toBe(false);
  });

  it('filters by dimension, organism, and search query, and groups by system', () => {
    const only2d = filterDiagrams(diagrams, { kind: 'section' });
    expect(only2d.length).toBeGreaterThan(10);
    expect(only2d.every(d => d.kind === 'section')).toBe(true);

    const plants = filterDiagrams(diagrams, { organism: 'Plants' });
    expect(plants.length).toBeGreaterThan(5);
    expect(plants.every(d => d.organism === 'Plants')).toBe(true);

    const femurSearch = filterDiagrams(diagrams, { query: 'femur' });
    expect(femurSearch.some(d => d.id === 'human-skeleton')).toBe(true);

    const grouped = groupDiagramsBySystem(diagrams);
    expect(grouped[0].group).toBe('Whole body');
    expect(grouped.some(g => g.group === 'Skeleton and muscles')).toBe(true);
  });
});

describe('diagramQuiz bilateral matching & Click the femur', () => {
  const diagrams = getQuizzableDiagrams();
  const skeleton = diagrams.find(d => d.id === 'human-skeleton')!;
  const lsHeart = diagrams.find(d => d.id === 'ls-heart')!;
  const body = diagrams.find(d => d.id === 'human-body')!;

  it('groups left-femur and right-femur into "Click the femur" and accepts either side', () => {
    const targets = buildQuizTargets(skeleton);
    const femur = targets.find(t => t.id === 'femur');
    expect(femur).toBeDefined();
    expect(femur!.prompt).toBe('Click the femur');
    expect(femur!.bilateral).toBe(true);
    expect(femur!.acceptedIds).toEqual(['left-femur', 'right-femur']);

    const hitLeft = checkPartClick(skeleton, femur!, 'left-femur');
    expect(hitLeft.correct).toBe(true);
    expect(hitLeft.matchedPartId).toBe('left-femur');

    const hitRight = checkPartClick(skeleton, femur!, 'right-femur');
    expect(hitRight.correct).toBe(true);
    expect(hitRight.matchedPartId).toBe('right-femur');

    // Also works when target is passed as bare string "femur"
    expect(checkPartClick(skeleton, 'femur', 'right-femur').correct).toBe(true);
    expect(checkPartClick(skeleton, 'femur', 'left-tibia').correct).toBe(false);
  });

  it('enforces explicit side when target asks for left femur or left ventricle', () => {
    expect(checkPartClick(skeleton, 'left-femur', 'left-femur').correct).toBe(true);
    expect(checkPartClick(skeleton, 'left-femur', 'right-femur').correct).toBe(false);

    const heartTargets = buildQuizTargets(lsHeart);
    const leftVentricle = heartTargets.find(t => t.id === 'part-left-ventricle')!;
    expect(leftVentricle.prompt).toBe('Click the left ventricle');
    expect(leftVentricle.bilateral).toBe(false);

    expect(checkPartClick(lsHeart, leftVentricle, 'part-left-ventricle').correct).toBe(true);
    expect(checkPartClick(lsHeart, leftVentricle, 'part-right-ventricle').correct).toBe(false);
  });

  it('accepts X-ray clicks when the target is anywhere under the pointer', () => {
    const heart = buildQuizTargets(body).find(t => t.id === 'heart')!;
    const hit = checkPartClick(body, heart, 'skin', ['skin', 'muscles', 'heart']);
    expect(hit.correct).toBe(true);
    expect(hit.matchedPartId).toBe('heart');

    const miss = checkPartClick(body, heart, 'skin', ['skin', 'muscles', 'liver'], 0);
    expect(miss.correct).toBe(false);
    expect(miss.misses).toBe(1);
    expect(miss.reveal).toBe(false);

    const secondMiss = checkPartClick(body, heart, 'liver', ['skin', 'liver'], 1);
    expect(secondMiss.correct).toBe(false);
    expect(secondMiss.misses).toBe(2);
    expect(secondMiss.reveal).toBe(true);
  });

  it('formats prompts and parses bilateral parts cleanly', () => {
    expect(formatClickPrompt('Femur')).toBe('Click the femur');
    expect(formatClickPrompt('Golgi apparatus')).toBe('Click the Golgi apparatus');
    expect(formatClickPrompt('70S ribosomes')).toBe('Click the 70S ribosomes');
    expect(formatClickPrompt('')).toBe('Click the structure');

    expect(parseBilateralPart('navicular-bone-of-left-foot', 'Navicular bone of left foot')).toEqual({
      side: 'left',
      baseId: 'navicular-bone-of-foot',
      baseLabel: 'Navicular bone of foot',
    });
  });
});

describe('diagramQuiz rounds & scoring', () => {
  const diagrams = getQuizzableDiagrams();
  const skeleton = diagrams.find(d => d.id === 'human-skeleton')!;
  const leaf = diagrams.find(d => d.id === 'ts-dicot-leaf')!;

  it('builds deterministic rounds for 3D and 2D diagrams without duplicates', () => {
    const r1 = buildQuizRound(skeleton, { count: 8, seed: 123 });
    const r2 = buildQuizRound(skeleton, { count: 8, seed: 123 });
    expect(r1).toHaveLength(8);
    expect(r1.map(q => q.id)).toEqual(r2.map(q => q.id));
    expect(new Set(r1.map(q => q.id)).size).toBe(8);

    const leafRound = buildQuizRound(leaf, { count: 50, seed: 9 });
    expect(leafRound.length).toBe(leaf.parts.length);
  });

  it('computes accurate round summary, percentage, and best streak', () => {
    const summary = computeRoundSummary(leaf, [
      { targetId: 'part-cuticle', label: 'Cuticle', correct: true, attempts: 1, skipped: false, revealed: false },
      { targetId: 'part-xylem', label: 'Xylem', correct: true, attempts: 2, skipped: false, revealed: false },
      { targetId: 'part-phloem', label: 'Phloem', correct: false, attempts: 2, skipped: false, revealed: true },
      { targetId: 'part-palisade', label: 'Palisade mesophyll', correct: true, attempts: 1, skipped: false, revealed: false },
    ]);

    expect(summary.diagramId).toBe('ts-dicot-leaf');
    expect(summary.topic).toBe('Leaves');
    expect(summary.correct).toBe(3);
    expect(summary.total).toBe(4);
    expect(summary.score).toBe(0.75);
    expect(summary.percent).toBe(75);
    expect(summary.bestStreak).toBe(2);

    // Edge case: empty outcomes
    const empty = computeRoundSummary(leaf, []);
    expect(empty.score).toBe(0);
    expect(empty.percent).toBe(0);
    expect(empty.bestStreak).toBe(0);
  });
});
