/**
 * Axios API 客户端：统一设置 /api/v1 基础路径和请求超时。
 */

import axios from 'axios';

export const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL ?? '/api/v1',
  timeout: 20000,
});
