import type { AgentConfirmationHistoryItem } from '../../api/types';

export function visibleConfirmation(store: Storage, key: string, card?: AgentConfirmationHistoryItem | null) {
  if (!card || card.confirmation_id === store.getItem(key + '.hidden')) return null;
  if (card.confirmation_id === store.getItem(key + '.used')) return { ...card, status: 'used' as const };
  return card;
}

// 只保存线程编号、页面标识和已取消的确认编号，不缓存消息正文或执行令牌。
export function archiveThread(store: Storage, key: string) {
  const id = store.getItem(key);
  if (id && /^THREAD-[\w-]+$/.test(id)) {
    const ids = new Set([id, ...archivedThreads(store, key)]);
    store.setItem(key + '.archive', [...ids].join(','));
  }
  store.removeItem(key);
  store.removeItem(key + '.hidden');
  store.removeItem(key + '.manual');
  store.removeItem(key + '.linked');
  store.removeItem(key + '.used');
}

export function archivedThreads(store: Storage, key: string) {
  return (store.getItem(key + '.archive') ?? '').split(',').filter(s => /^THREAD-[\w-]+$/.test(s));
}

export function activatePage(store: Storage, key: string, scope: string) {
  // 旧版本没有页面归属，不能证明安全时只提供历史回看。
  if (store.getItem(key + '.page') !== scope) archiveThread(store, key);
  store.setItem(key + '.page', scope);
  return store.getItem(key);
}

export function clearThreads(store: Storage, key: string) {
  for (const suffix of ['', '.page', '.manual', '.linked', '.hidden', '.used', '.archive']) store.removeItem(key + suffix);
}
