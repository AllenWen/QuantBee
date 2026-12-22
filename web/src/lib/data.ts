'use client';

import { useEffect, useState } from 'react';
import type { CompanyData, Entry, IssuerEntry, MarketIndex, PublicScans, TasksFile } from './types';

export const validTicker = (id: string) => /^\d{5,6}\.(SH|SZ|HK)$/.test(id);
export const profileUrl = (id: string) => `/data/companies/${encodeURIComponent(id)}.json`;
export const issuerUrl = (issuerId: string) =>
  `/data/public/companies/${encodeURIComponent(issuerId)}.json`;
export const tasksUrl = () => '/data/public/tasks.json';
export const scansUrl = () => '/data/public/scans.json';

// The search dialog and list pages share one index. Company pages read the
// per-ticker pointer first, then the full published issuer profile.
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

async function loadCompany(id: string, signal?: AbortSignal) {
  if (!validTicker(id)) throw new Error('无效公司代码');
  const pointer = await readJson<CompanyData['pointer']>(profileUrl(id), signal);
  if (pointer.ticker !== id) throw new Error('档案代码不一致');
  const issuer = await readJson<CompanyData['issuer']>(issuerUrl(pointer.public_profile), signal);
  if (issuer.issuer_id !== pointer.issuer_id) throw new Error('公开档案与证券不匹配');
  return { pointer, issuer } satisfies CompanyData;
}

function loadTasks(signal?: AbortSignal) {
  return readJson<TasksFile>(tasksUrl(), signal);
}

function loadScans(signal?: AbortSignal) {
  return readJson<PublicScans>(scansUrl(), signal);
}

function useData<T>(key: string, load: (key: string, signal?: AbortSignal) => Promise<T>) {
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
export const useTasks = () => useData('tasks', () => loadTasks());
export const useScans = () => useData('scans', () => loadScans());

/** 同一公司多个上市地点只算一家公司；列表行 = 发行主体字段 + 该证券的行情与初筛估值。 */
export function flatten(index: MarketIndex): Entry[] {
  return index.companies.flatMap((issuer: IssuerEntry) =>
    issuer.securities.map(security => ({ ...issuer, ...security })));
}
