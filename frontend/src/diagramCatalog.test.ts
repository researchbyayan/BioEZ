import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DIAGRAM_BY_ID, ModelLoadError, loadModel } from './diagramCatalog';
import type { Bridge, ModelLoadResult } from './types';

function setBioez(bridge?: Partial<Bridge>) {
  if (bridge) {
    vi.stubGlobal('window', { bioez: bridge });
  } else {
    vi.stubGlobal('window', {});
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('diagramCatalog.loadModel', () => {
  it('loads verified bytes via window.bioez.loadModel and slices non-zero Uint8Array views cleanly', async () => {
    const backing = new Uint8Array([0x00, 0x67, 0x6c, 0x54, 0x46, 0x02, 0x00, 0xff]);
    const slice = backing.subarray(1, 7);
    const loadMock = vi.fn(async (): Promise<ModelLoadResult> => ({ ok: true, data: slice }));
    setBioez({ loadModel: loadMock });

    const result = await loadModel('animal-cell');

    expect(loadMock).toHaveBeenCalledWith('animal-cell');
    expect(result.glb).toBeInstanceOf(ArrayBuffer);
    expect(Array.from(new Uint8Array(result.glb))).toEqual([0x67, 0x6c, 0x54, 0x46, 0x02, 0x00]);
    expect(result.parts.length).toBeGreaterThan(5);
    expect(result.parts.some(p => p.id === 'nucleus')).toBe(true);
  });

  it('throws ModelLoadError when Electron loadModel reports failure', async () => {
    const loadMock = vi.fn(async (): Promise<ModelLoadResult> => ({
      ok: false,
      message: 'Offline: could not download model.',
    }));
    setBioez({ loadModel: loadMock });

    await expect(loadModel('animal-cell')).rejects.toMatchObject({
      name: 'ModelLoadError',
      code: 'load_failed',
      cancelled: false,
      message: 'Offline: could not download model.',
    });
  });

  it('throws cancelled ModelLoadError when Electron loadModel reports cancellation', async () => {
    const loadMock = vi.fn(async (): Promise<ModelLoadResult> => ({
      ok: false,
      cancelled: true,
      message: 'Download cancelled.',
    }));
    setBioez({ loadModel: loadMock });

    let caught: unknown;
    try {
      await loadModel('organ-heart');
    } catch (err) {
      caught = err;
    }
    expect(caught).toBeInstanceOf(ModelLoadError);
    expect((caught as ModelLoadError).cancelled).toBe(true);
    expect((caught as ModelLoadError).code).toBe('cancelled');
    expect((caught as ModelLoadError).message).toBe('Download cancelled.');
  });

  it('wraps IPC rejection errors cleanly in ModelLoadError', async () => {
    const loadMock = vi.fn(async () => {
      throw new Error("Error invoking remote method 'bioez:load-model': Error: Checksum mismatch.");
    });
    setBioez({ loadModel: loadMock });

    await expect(loadModel('animal-cell')).rejects.toMatchObject({
      name: 'ModelLoadError',
      cancelled: false,
      message: 'Checksum mismatch.',
    });
  });

  it('rejects unknown model ids without calling Electron IPC', async () => {
    const loadMock = vi.fn();
    setBioez({ loadModel: loadMock });

    await expect(loadModel('does-not-exist')).rejects.toMatchObject({
      name: 'ModelLoadError',
      cancelled: false,
      message: 'Unknown model.',
    });
    expect(loadMock).not.toHaveBeenCalled();
  });

  it('falls back to Vite dev server fetch when Electron bridge is absent', async () => {
    setBioez(undefined);
    const bytes = new Uint8Array([1, 2, 3, 4]).buffer;
    const fetchMock = vi.fn(async () => ({
      ok: true,
      arrayBuffer: async () => bytes,
    }));
    vi.stubGlobal('fetch', fetchMock);

    const result = await loadModel('animal-cell');
    expect(fetchMock).toHaveBeenCalledWith('/src/diagrams/models/animal-cell.glb');
    expect(new Uint8Array(result.glb)).toEqual(new Uint8Array([1, 2, 3, 4]));
    expect(result.parts.length).toBeGreaterThan(5);
  });

  it('throws ModelLoadError when dev server fetch returns non-OK status', async () => {
    setBioez(undefined);
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false })));

    await expect(loadModel('animal-cell')).rejects.toBeInstanceOf(ModelLoadError);
  });
});

describe('bundle and catalog invariants', () => {
  it('does not inline .glb assets in diagramCatalog.ts or vite.config.ts', () => {
    const catalogSrc = readFileSync(new URL('./diagramCatalog.ts', import.meta.url), 'utf8');
    expect(catalogSrc).not.toMatch(/import\.meta\.glob[^;\n]*\.glb/);
    expect(catalogSrc).not.toContain('?inline');

    const viteSrc = readFileSync(new URL('../../vite.config.ts', import.meta.url), 'utf8');
    expect(viteSrc).not.toContain('**/*.glb');
    expect(viteSrc).not.toContain('huggingface.co');
  });

  it('maps built-in 2D twins for models that have them', () => {
    const heart = DIAGRAM_BY_ID['organ-heart'];
    expect(heart?.kind).toBe('model');
    expect(heart?.twin).toBe('ls-heart');
    expect(DIAGRAM_BY_ID[heart.twin!]?.kind).toBe('section');

    const cell = DIAGRAM_BY_ID['animal-cell'];
    expect(cell?.kind).toBe('model');
    expect(cell?.twin).toBeUndefined();
  });
});
