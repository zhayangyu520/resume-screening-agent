import { apiClient } from './client';

/** 从 Content-Disposition 中解析 UTF-8 或 ASCII 文件名。 */
export function parseFileName(disposition: string | undefined, fallback: string): string {
  if (!disposition) return fallback;
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(disposition);
  if (encoded?.[1]) {
    try {
      return decodeURIComponent(encoded[1]);
    } catch {
      // 非法编码时回退到 ASCII 文件名。
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  return plain?.[1] || fallback;
}

/** 触发浏览器保存 Blob，随后释放对象 URL。 */
export function saveBlob(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  // 延迟释放对象 URL，避免 Edge/Chrome 在下载真正开始前取消 Blob 下载。
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** 下载候选人当前/指定任务的原始简历文件。 */
export async function downloadCandidateSourceFile(candidateCode: string, taskCode?: string) {
  const response = await apiClient.get<Blob>(
    '/candidates/' + encodeURIComponent(candidateCode) + '/source-file',
    {
      params: taskCode ? { task_code: taskCode } : undefined,
      responseType: 'blob',
    },
  );
  const fileName = parseFileName(
    response.headers['content-disposition'] as string | undefined,
    'resume-source-file',
  );
  saveBlob(response.data, fileName);
  return fileName;
}

/** 按文件业务编号下载原始文件，供上传/任务页面复用。 */
export async function downloadStoredFile(fileCode: string) {
  const response = await apiClient.get<Blob>(
    '/files/' + encodeURIComponent(fileCode) + '/download',
    { responseType: 'blob' },
  );
  const fileName = parseFileName(
    response.headers['content-disposition'] as string | undefined,
    'resume-source-file',
  );
  saveBlob(response.data, fileName);
  return fileName;
}
