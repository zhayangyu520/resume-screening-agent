import { apiClient } from './client';
import type { ScreeningTaskListPage } from './types';

/** 读取真实筛选任务列表，供工作台和结果入口使用。 */
export async function listScreeningTasks(params: { page?: number; page_size?: number } = {}) {
  return (await apiClient.get<ScreeningTaskListPage>('/screening-tasks', { params })).data;
}
