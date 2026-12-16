/**
 * Axios API 客户端：统一 /api/v1 基础路径、请求超时、Bearer 鉴权头与 401 刷新。
 *
 * 401 处理策略：
 * - /auth/login 的 401 是用户名或密码错误，直接交给登录页展示，不刷新；
 * - /auth/refresh 的 401 说明 Refresh Token 已失效，清空登录态并跳登录；
 * - 其余请求 401 时尝试刷新令牌，成功后仅重试原请求一次；
 * - 同一时刻只允许一个刷新请求，并发请求复用同一个 Promise（单飞）；
 * - 403、网络错误和其他状态码不触发刷新。
 *
 * 安全约束：Token 只写入请求头，不输出到 console、URL 或错误提示。
 */

import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { clearSession, getAccessToken, getRefreshToken, saveTokens } from './session';
import type { TokenResponse } from './types';

const LOGIN_PATH = '/login';
const baseURL = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

/** 未授权跳转处理器，由 App 用 React Router 的 navigate 注册；默认整页跳转。 */
let unauthorizedHandler: () => void = () => {
  window.location.assign(LOGIN_PATH);
};

/** 注册 SPA 内的未授权跳转，避免整页刷新。 */
export function setUnauthorizedHandler(handler: () => void): void {
  unauthorizedHandler = handler;
}

/** 触发统一的未授权跳转：SSE 等非 Axios 请求也复用同一登录跳转逻辑。 */
export function notifyUnauthorized(): void {
  redirectToLogin();
}

function redirectToLogin(): void {
  if (window.location.pathname !== LOGIN_PATH) {
    unauthorizedHandler();
  }
}

export const apiClient = axios.create({
  baseURL,
  timeout: 20000,
});

/** 刷新专用实例：不挂拦截器，避免刷新请求自身的 401 再次进入刷新流程。 */
const refreshClient = axios.create({
  baseURL,
  timeout: 20000,
});

/** 单飞刷新：并发 401 共用同一个刷新 Promise。 */
let refreshPromise: Promise<string> | null = null;

/** 主动刷新令牌，成功返回新的 access_token；失败时抛出错误。 */
export function refreshAccessToken(): Promise<string> {
  if (refreshPromise) return refreshPromise;
  const refreshToken = getRefreshToken();
  if (!refreshToken) {
    return Promise.reject(new Error('缺少 Refresh Token'));
  }

  refreshPromise = refreshClient
    .post<TokenResponse>('/auth/refresh', { refresh_token: refreshToken })
    .then((response) => {
      saveTokens(response.data.access_token, response.data.refresh_token);
      return response.data.access_token;
    })
    .finally(() => {
      refreshPromise = null;
    });

  return refreshPromise;
}

/** 请求拦截器：有令牌时自动附带 Bearer 头。 */
apiClient.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const accessToken = getAccessToken();
  if (accessToken) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

interface RetryConfig extends InternalAxiosRequestConfig {
  /** 原请求是否已重试过，防止无限重试。 */
  _retry?: boolean;
}

/** 响应拦截器：401 单飞刷新 + 原请求重试一次。 */
apiClient.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetryConfig | undefined;
    const status = error.response?.status;
    const url = original?.url ?? '';

    // 非 401（含 403 与网络错误）或缺少请求配置，直接抛出。
    if (status !== 401 || !original) {
      return Promise.reject(error);
    }

    // 登录失败由登录页展示后端 detail，不触发刷新。
    if (url.includes('/auth/login')) {
      return Promise.reject(error);
    }

    // 刷新接口自身的 401：Refresh Token 失效，清空登录态并跳登录。
    if (url.includes('/auth/refresh')) {
      clearSession();
      redirectToLogin();
      return Promise.reject(error);
    }

    // 已重试过仍 401：停止重试。
    if (original._retry) {
      clearSession();
      redirectToLogin();
      return Promise.reject(error);
    }

    original._retry = true;
    try {
      const accessToken = await refreshAccessToken();
      original.headers.Authorization = `Bearer ${accessToken}`;
      return apiClient.request(original);
    } catch {
      clearSession();
      redirectToLogin();
      return Promise.reject(error);
    }
  },
);
