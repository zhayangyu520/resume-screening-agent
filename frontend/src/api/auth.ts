/**
 * 认证业务封装：登录、退出、恢复登录态和主动刷新令牌。
 * 令牌的读写由 session 模块负责，HTTP 请求统一走 apiClient。
 */

import { apiClient, refreshAccessToken } from './client';
import { clearSession, getAccessToken, saveCurrentUser, saveTokens } from './session';
import type { CurrentUser, LoginRequest, TokenResponse } from './types';

/** 从后端错误中提取 detail 作为提示；不读取请求头或令牌，避免泄露。 */
export function authErrorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response;
    const detail = response?.data?.detail;
    if (typeof detail === 'string' && detail.length > 0) {
      return detail;
    }
  }
  return '登录失败，请稍后重试';
}

/** 拉取当前用户并写入登录态。 */
async function fetchCurrentUser(): Promise<CurrentUser> {
  const { data } = await apiClient.get<CurrentUser>('/auth/me');
  saveCurrentUser(data);
  return data;
}

/** 登录：保存令牌后立即获取用户，成功后由调用方跳转 /dashboard。 */
export async function login(payload: LoginRequest): Promise<void> {
  const { data } = await apiClient.post<TokenResponse>('/auth/login', payload);
  saveTokens(data.access_token, data.refresh_token);
  await fetchCurrentUser();
}

/** 退出登录：清空 sessionStorage 中的登录态。 */
export function logout(): void {
  clearSession();
}

/** 页面刷新后恢复登录态：无令牌直接返回；失败则清空登录态。 */
export async function restoreSession(): Promise<CurrentUser | null> {
  if (!getAccessToken()) return null;
  try {
    return await fetchCurrentUser();
  } catch {
    clearSession();
    return null;
  }
}

/** 主动刷新会话令牌，供需要在关键操作前续期的场景调用。 */
export async function refreshSession(): Promise<string> {
  return refreshAccessToken();
}
