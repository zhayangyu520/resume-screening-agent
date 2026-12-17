import { apiClient } from './client';
import type { ScreeningTaskListPage, TaskStatusResponse } from './types';

/** 读取真实筛选任务列表，供工作台和结果入口使用。 */
export async function listScreeningTasks(params: { page?: number; page_size?: number } = {}) {
  return (await apiClient.get<ScreeningTaskListPage>('/screening-tasks', { params })).data;
}

/** 取消排队中或运行中的筛选任务。 */
export async function cancelScreeningTask(taskId: string) {
  return (
    await apiClient.post<TaskStatusResponse>(
      '/screening-tasks/' + encodeURIComponent(taskId) + '/cancel',
    )
  ).data;
}

/** 仅重新排队解析失败的文件，保留已成功结果。 */
export async function retryFailedScreeningTask(taskId: string) {
  return (
    await apiClient.post<TaskStatusResponse>(
      '/screening-tasks/' + encodeURIComponent(taskId) + '/retry-failed',
    )
  ).data;
}
