import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import {
  createStreamStore,
  STREAM_BATCH_HIDDEN_MS,
  STREAM_BATCH_OFFSCREEN_MS,
  STREAM_BATCH_VISIBLE_MS,
} from './streamStore';

describe('streamStore',()=>{
  beforeEach(()=>{vi.useFakeTimers();});
  afterEach(()=>{vi.useRealTimers();});

  it('commits token #1 at 0 ms and batches subsequent visible deltas at 33 ms',()=>{
    const store=createStreamStore({isHidden:()=>false});
    const snapshots:string[]=[];
    const unsub=store.subscribe(()=>snapshots.push(store.getSnapshot()));

    store.pushDelta('ATP');
    expect(store.getSnapshot()).toBe('ATP');
    expect(snapshots).toEqual(['ATP']);

    store.pushDelta(' powers');
    store.pushDelta(' cellular');
    store.pushDelta(' work.');
    expect(store.getSnapshot()).toBe('ATP');
    expect(store.getBuffered()).toBe('ATP powers cellular work.');

    vi.advanceTimersByTime(STREAM_BATCH_VISIBLE_MS-1);
    expect(store.getSnapshot()).toBe('ATP');
    expect(snapshots).toHaveLength(1);

    vi.advanceTimersByTime(1);
    expect(store.getSnapshot()).toBe('ATP powers cellular work.');
    expect(snapshots).toEqual(['ATP','ATP powers cellular work.']);
    unsub();
  });

  it('batches deltas at 100 ms when offscreen and 200 ms when hidden',()=>{
    let hidden=false;
    const store=createStreamStore({isHidden:()=>hidden});
    const snapshots:string[]=[];
    store.subscribe(()=>snapshots.push(store.getSnapshot()));

    store.pushDelta('First');
    expect(snapshots).toEqual(['First']);

    store.setVisible(false);
    store.pushDelta(' offscreen');
    vi.advanceTimersByTime(STREAM_BATCH_VISIBLE_MS);
    expect(store.getSnapshot()).toBe('First');
    vi.advanceTimersByTime(STREAM_BATCH_OFFSCREEN_MS-STREAM_BATCH_VISIBLE_MS-1);
    expect(store.getSnapshot()).toBe('First');
    vi.advanceTimersByTime(1);
    expect(store.getSnapshot()).toBe('First offscreen');

    hidden=true;
    store.pushDelta(' hidden');
    vi.advanceTimersByTime(STREAM_BATCH_OFFSCREEN_MS);
    expect(store.getSnapshot()).toBe('First offscreen');
    vi.advanceTimersByTime(STREAM_BATCH_HIDDEN_MS-STREAM_BATCH_OFFSCREEN_MS-1);
    expect(store.getSnapshot()).toBe('First offscreen');
    vi.advanceTimersByTime(1);
    expect(store.getSnapshot()).toBe('First offscreen hidden');
  });

  it('flushes immediately on commit() and resets cleanly on clear() so the next stream commits at 0 ms',()=>{
    const store=createStreamStore({isHidden:()=>false});
    const notifications:string[]=[];
    store.subscribe(()=>notifications.push(store.getSnapshot()));

    store.pushDelta('Helix');
    store.pushDelta(' turn');
    expect(store.getSnapshot()).toBe('Helix');

    const committed=store.commit();
    expect(committed).toBe('Helix turn');
    expect(store.getSnapshot()).toBe('Helix turn');
    expect(notifications).toEqual(['Helix','Helix turn']);

    // Pending timer was cancelled; advancing timers produces no duplicate notification.
    vi.advanceTimersByTime(200);
    expect(notifications).toHaveLength(2);

    store.clear();
    expect(store.getSnapshot()).toBe('');
    expect(store.getBuffered()).toBe('');
    expect(notifications).toEqual(['Helix','Helix turn','']);

    // New stream token #1 commits synchronously at 0 ms again.
    store.pushDelta('Next');
    expect(store.getSnapshot()).toBe('Next');
    expect(notifications).toEqual(['Helix','Helix turn','','Next']);
  });

  it('supports setText() for full draft updates with 0 ms first commit and coalescing',()=>{
    const store=createStreamStore({isHidden:()=>false});
    const notifications:string[]=[];
    store.subscribe(()=>notifications.push(store.getSnapshot()));

    store.setText('Step 1');
    expect(store.getSnapshot()).toBe('Step 1');
    expect(notifications).toEqual(['Step 1']);

    store.setText('Step 1: Glycolysis');
    store.setText('Step 1: Glycolysis occurs in the cytosol.');
    expect(store.getSnapshot()).toBe('Step 1');

    vi.advanceTimersByTime(STREAM_BATCH_VISIBLE_MS);
    expect(store.getSnapshot()).toBe('Step 1: Glycolysis occurs in the cytosol.');
    expect(notifications).toHaveLength(2);
  });
});
