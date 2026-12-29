import {useSyncExternalStore} from 'react';

export const STREAM_BATCH_VISIBLE_MS = 33;
export const STREAM_BATCH_OFFSCREEN_MS = 100;
export const STREAM_BATCH_HIDDEN_MS = 200;

export interface StreamStoreOptions {
  isHidden?: () => boolean;
}

export interface StreamStore {
  subscribe(listener: () => void): () => void;
  getSnapshot(): string;
  getBuffered(): string;
  setVisible(visible: boolean): void;
  pushDelta(delta: string): void;
  setText(fullText: string): void;
  commit(): string;
  clear(): void;
}

const defaultIsHidden = () => typeof document !== 'undefined' && document.hidden;

export function createStreamStore(options: StreamStoreOptions = {}): StreamStore {
  const isHidden = options.isHidden ?? defaultIsHidden;
  const listeners = new Set<() => void>();
  let committedText = '';
  let pendingText = '';
  let hasFirstCommitted = false;
  let visible = true;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let scheduledDelay = 0;

  const notify = () => {
    for (const listener of listeners) listener();
  };

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
      scheduledDelay = 0;
    }
  };

  const currentDelay = () => {
    if (isHidden()) return STREAM_BATCH_HIDDEN_MS;
    if (!visible) return STREAM_BATCH_OFFSCREEN_MS;
    return STREAM_BATCH_VISIBLE_MS;
  };

  const flush = () => {
    clearTimer();
    if (committedText === pendingText) return;
    committedText = pendingText;
    notify();
  };

  const scheduleFlush = () => {
    const delay = currentDelay();
    if (timer !== null) {
      if (delay < scheduledDelay) {
        clearTimer();
      } else {
        return;
      }
    }
    scheduledDelay = delay;
    timer = setTimeout(flush, delay);
  };

  const onVisibilityChange = () => {
    if (!isHidden() && pendingText !== committedText) {
      scheduleFlush();
    }
  };

  const attachVisibility = () => {
    if (!options.isHidden && typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisibilityChange);
    }
  };

  const detachVisibility = () => {
    if (!options.isHidden && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', onVisibilityChange);
    }
  };

  return {
    subscribe(listener) {
      const wasEmpty = listeners.size === 0;
      listeners.add(listener);
      if (wasEmpty) attachVisibility();
      return () => {
        listeners.delete(listener);
        if (listeners.size === 0) detachVisibility();
      };
    },
    getSnapshot() {
      return committedText;
    },
    getBuffered() {
      return pendingText;
    },
    setVisible(nextVisible) {
      if (visible === nextVisible) return;
      visible = nextVisible;
      if (visible && pendingText !== committedText && !isHidden()) {
        scheduleFlush();
      }
    },
    pushDelta(delta) {
      if (!delta) return;
      pendingText += delta;
      if (!hasFirstCommitted) {
        clearTimer();
        hasFirstCommitted = true;
        committedText = pendingText;
        notify();
        return;
      }
      scheduleFlush();
    },
    setText(fullText) {
      if (fullText === pendingText && fullText === committedText) return;
      pendingText = fullText;
      if (!hasFirstCommitted && fullText.length > 0) {
        clearTimer();
        hasFirstCommitted = true;
        committedText = pendingText;
        notify();
        return;
      }
      if (fullText.length === 0) {
        clearTimer();
        hasFirstCommitted = false;
        if (committedText !== '') {
          committedText = '';
          notify();
        }
        return;
      }
      scheduleFlush();
    },
    commit() {
      clearTimer();
      if (pendingText.length > 0) hasFirstCommitted = true;
      if (committedText !== pendingText) {
        committedText = pendingText;
        notify();
      }
      return committedText;
    },
    clear() {
      clearTimer();
      hasFirstCommitted = false;
      visible = true;
      const hadContent = committedText !== '' || pendingText !== '';
      committedText = '';
      pendingText = '';
      if (hadContent) notify();
    },
  };
}

export const draftStreamStore = createStreamStore();

export function useStreamText(store: StreamStore = draftStreamStore): string {
  return useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);
}
