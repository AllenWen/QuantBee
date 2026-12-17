'use client';

import { useEffect, useState } from 'react';
import type { Company, MarketIndex } from './types';

export const validTicker = (id: string) => /^\d{5,6}\.(SH|SZ|HK)$/.test(id);
export const profileUrl = (id: string) => `/data/companies/${encodeURIComponent(id)}.json`;

// The search dialog and list pages share one index. Profiles are requested only
// for the current page, not imported into the bundle or fetched for the whole market.
let marketRequest: Promise<MarketIndex> | undefined;
async function readJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

function loadIndex() {
  marketRequest ??= readJson<MarketIndex>('/data/index.json').catch(error => {
    marketRequest = undefined;
    throw error;
  });
  return marketRequest;
}

async function loadCompany(id: string, signal: AbortSignal) {
  if (!validTicker(id)) throw new Error('无效公司代码');
  const data = await readJson<Company>(profileUrl(id), signal);
  if (data.ticker !== id) throw new Error('档案代码不一致');
  return data;
}

function useData<T>(key: string, load: (key: string, signal: AbortSignal) => Promise<T>) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<{ key: string; data?: T; error?: boolean }>();
  useEffect(() => {
    const controller = new AbortController();
    load(key, controller.signal).then(
      data => { if (!controller.signal.aborted) setState({ key, data }); },
      () => { if (!controller.signal.aborted) setState({ key, error: true }); },
    );
    return () => controller.abort();
  }, [key, load, attempt]);
  function retry() {
    setState(undefined);
    setAttempt(n => n + 1);
  }
  return { ...(state?.key === key ? state : undefined), retry };
}

export const useIndex = () => useData('market', loadIndex);
export const useCompany = (id: string) => useData(id, loadCompany);
