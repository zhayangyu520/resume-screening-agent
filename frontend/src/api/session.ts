/**
 * 登录态存储：V1 使用 sessionStorage 保存 access_token、refresh_token 和 currentUser。
 *
 * 设计要点：
 * - 不使用 localStorage，标签页关闭即失效；
 * - 令牌只在内存与 sessionStorage 之间流转，绝不打印到 console、URL 或错误提示；
 * - 通过 useSyncExternalStore 向 React 组件发布登录态变化，避免各页面各自读取造成不一致。
 */

import { useSyncExternalStore } from 'react';
import type { CurrentUser } from './types';

const KEYS = {
  accessToken: 'rs_access_token',
  refreshToken: 'rs_refresh_token',
  currentUser: 'rs_current_user',
} as const;

/** 对外发布的登录态快照。引用不可变，便于 useSyncExternalStore 比较。 */
export interface AuthState {
  accessToken: string | null;
  refreshToken: string | null;
  currentUser: CurrentUser | null;
}

function readUser(): CurrentUser | null {
  const raw = sessionStorage.getItem(KEYS.currentUser);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as CurrentUser;
    // 只接受结构完整的用户对象，避免旧数据或脏数据导致界面异常。
    if (
      typeof parsed.id === 'number' &&
      typeof parsed.username === 'string' &&
      typeof parsed.role === 'string' &&
      typeof parsed.is_active === 'boolean'
    ) {
      return parsed;
    }
  } catch {
    // 解析失败视为未登录，不输出原始内容（可能含敏感信息）。
  }
  return null;
}

function read(): AuthState {
  return {
    accessToken: sessionStorage.getItem(KEYS.accessToken),
    refreshToken: sessionStorage.getItem(KEYS.refreshToken),
    currentUser: readUser(),
  };
}

let state: AuthState = read();
const listeners = new Set<() => void>();

function emit(): void {
  listeners.forEach((listener) => listener());
}

/** 写入并广播新的登录态；null 值会删除对应键。 */
function update(next: AuthState): void {
  state = next;
  if (next.accessToken) sessionStorage.setItem(KEYS.accessToken, next.accessToken);
  else sessionStorage.removeItem(KEYS.accessToken);
  if (next.refreshToken) sessionStorage.setItem(KEYS.refreshToken, next.refreshToken);
  else sessionStorage.removeItem(KEYS.refreshToken);
  if (next.currentUser) sessionStorage.setItem(KEYS.currentUser, JSON.stringify(next.currentUser));
  else sessionStorage.removeItem(KEYS.currentUser);
  emit();
}

/** 保存登录/刷新成功返回的令牌。 */
export function saveTokens(accessToken: string, refreshToken: string): void {
  update({ ...state, accessToken, refreshToken });
}

/** 保存当前用户（来自 /auth/me）。 */
export function saveCurrentUser(currentUser: CurrentUser): void {
  update({ ...state, currentUser });
}

/** 清空登录态：退出登录或刷新失败时调用。 */
export function clearSession(): void {
  update({ accessToken: null, refreshToken: null, currentUser: null });
}

export function getAccessToken(): string | null {
  return state.accessToken;
}

export function getRefreshToken(): string | null {
  return state.refreshToken;
}

export function getCurrentUser(): CurrentUser | null {
  return state.currentUser;
}

/** React 订阅入口。 */
export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getSnapshot(): AuthState {
  return state;
}

/** 组件中读取登录态：const { currentUser, accessToken } = useAuth()。 */
export function useAuth(): AuthState {
  return useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
}
