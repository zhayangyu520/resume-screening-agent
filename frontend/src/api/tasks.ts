import { apiClient } from './client';
import { parseFileName, saveBlob } from './files';
import type { ScreeningTaskListPage, TaskStatusResponse } from './types';

export type TaskExportFormat = 'csv' | 'json' | 'pdf';

/** 读取真实筛选任务列表，供工作台和结果入口使用。 */
export async function listScreeningTasks(params: { page?: number; page_size?: number } = {}) {
  return (await apiClient.get<ScreeningTaskListPage>('/screening-tasks', { params })).data;
}

/** 读取单个筛选任务详情，包含冻结的岗位/JD版本与模型快照。 */
export async function getScreeningTask(taskId: string) {
  return (
    await apiClient.get<TaskStatusResponse>('/screening-tasks/' + encodeURIComponent(taskId))
  ).data;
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

/** 导出筛选结果 CSV、JSON 或 PDF，并从响应头解析文件名。 */
export async function exportScreeningTask(taskId: string, format: TaskExportFormat) {
  const encodedTaskId = encodeURIComponent(taskId);
  const endpoint =
    format === 'pdf'
      ? `/screening-tasks/${encodedTaskId}/report.pdf`
      : `/screening-tasks/${encodedTaskId}/export.${format}`;
  const response = await apiClient.get<Blob>(endpoint, { responseType: 'blob' });
  const fallbackName = `screening_${taskId}.${format}`;
  const fileName = parseFileName(
    response.headers['content-disposition'] as string | undefined,
    fallbackName,
  );
  saveBlob(response.data, fileName);
  return fileName;
}
