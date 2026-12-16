/**
 * 上传与任务页：先创建简历批次（当前只传 {}），再用 customRequest 经 apiClient 上传，
 * 同一批次的所有文件共用 batch_id；支持单文件失败重试；最后用岗位版本 + batch_code
 * 创建筛选任务并跳转任务详情页。所有请求走带 Bearer 的 apiClient，不维护本地 Token。
 *
 * 当前限制：文件接口只返回 stored / duplicate，没有解析完成状态，因此显示"已上传（待解析）"，
 * 不伪造解析成功；提交任务不要求所有文件解析完成（Worker 链路尚未接入）。
 */

import { InboxOutlined } from '@ant-design/icons';
import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  InputNumber,
  List,
  Select,
  Space,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd';
import type { UploadProps } from 'antd';
import { useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { apiClient } from '../api/client';
import { apiErrorMessage, isForbidden } from '../api/types';
import type {
  FileUploadResponse,
  JobSummary,
  ResumeBatch,
  ScreeningTaskCreate,
  TaskStatusResponse,
} from '../api/types';
import ErrorState from '../components/ErrorState';
import PageHeader from '../components/PageHeader';

const { Dragger } = Upload;

/** 单文件最大 20 MB。 */
const MAX_FILE_BYTES = 20 * 1024 * 1024;

type EntryStatus = 'uploading' | 'success' | 'error';

interface UploadEntry {
  uid: string;
  file: File;
  fileName: string;
  sizeBytes: number;
  mimeType: string;
  status: EntryStatus;
  percent: number;
  response?: FileUploadResponse;
  error?: string;
}

/** 从 JobDetailPage 跳转时携带的预选岗位信息。 */
interface UploadLocationState {
  jobCode?: string;
  jobVersionNo?: number;
}

/** 生成稳定幂等键：web-<随机串>，长度 8–64。 */
function makeIdempotencyKey(): string {
  const random = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
  return `web-${random}`.slice(0, 64);
}

function formatBytes(bytes: number): string {
  if (!bytes) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** index).toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

export default function UploadPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const preset = (location.state ?? null) as UploadLocationState | null;

  const [entries, setEntries] = useState<UploadEntry[]>([]);
  const [batch, setBatch] = useState<ResumeBatch | null>(null);
  const [selectedJobCode, setSelectedJobCode] = useState<string>(preset?.jobCode ?? '');
  const [versionNo, setVersionNo] = useState<number>(preset?.jobVersionNo ?? 1);
  const [taskCreating, setTaskCreating] = useState(false);
  const batchRef = useRef<ResumeBatch | null>(null);
  const batchPromiseRef = useRef<Promise<ResumeBatch> | null>(null);
  const idempotencyKeyRef = useRef<string | null>(null);

  const jobsQuery = useQuery({
    queryKey: ['jobs'],
    queryFn: async () => (await apiClient.get<JobSummary[]>('/jobs')).data,
  });

  const jobOptions = useMemo(
    () =>
      (jobsQuery.data ?? []).map((job) => ({
        value: job.job_id,
        label: `${job.title}（${job.job_id}，v${job.latest_version}）`,
      })),
    [jobsQuery.data],
  );

  /** 创建批次（只传 {}），并发调用共用同一个 Promise，避免重复建批次。 */
  async function ensureBatch(): Promise<ResumeBatch> {
    if (batchRef.current) return batchRef.current;
    if (batchPromiseRef.current) return batchPromiseRef.current;
    const promise = apiClient
      .post<ResumeBatch>('/resume-batches', {})
      .then(({ data }) => {
        batchRef.current = data;
        setBatch(data);
        return data;
      })
      .finally(() => {
        batchPromiseRef.current = null;
      });
    batchPromiseRef.current = promise;
    return promise;
  }

  function patchEntry(uid: string, patch: Partial<UploadEntry>): void {
    setEntries((prev) => prev.map((item) => (item.uid === uid ? { ...item, ...patch } : item)));
  }

  /** 上传单个文件：确保批次存在后，携带同一个 batch_id 经 apiClient 上传。 */
  async function uploadFile(entry: UploadEntry): Promise<void> {
    patchEntry(entry.uid, { status: 'uploading', percent: 0, error: undefined });
    try {
      const currentBatch = await ensureBatch();
      const formData = new FormData();
      formData.append('file', entry.file);
      formData.append('batch_id', String(currentBatch.id));
      const { data } = await apiClient.post<FileUploadResponse>('/files/upload', formData, {
        onUploadProgress: (event) => {
          const percent = event.total ? Math.round((event.loaded / event.total) * 100) : 50;
          patchEntry(entry.uid, { percent });
        },
      });
      patchEntry(entry.uid, { status: 'success', percent: 100, response: data });
      message.success(`${data.file_name} 已上传（待解析）`);
    } catch (error) {
      const detail = apiErrorMessage(error, '文件上传失败');
      patchEntry(entry.uid, { status: 'error', error: detail });
      // 不输出错误对象内容，避免请求头或令牌被写入控制台。
      message.error(`${entry.fileName} 上传失败：${detail}`);
    }
  }

  const customRequest: UploadProps['customRequest'] = async (options) => {
    const { file, onSuccess, onError } = options;
    const rawFile = file as File;
    const uid = `${Date.now()}-${rawFile.name}-${Math.random().toString(36).slice(2, 8)}`;

    if (rawFile.size > MAX_FILE_BYTES) {
      const reason = '单文件不能超过 20 MB';
      setEntries((prev) => [
        { uid, file: rawFile, fileName: rawFile.name, sizeBytes: rawFile.size, mimeType: rawFile.type, status: 'error', percent: 0, error: reason },
        ...prev,
      ]);
      message.error(`${rawFile.name}：${reason}`);
      onError?.(new Error(reason));
      return;
    }

    setEntries((prev) => [
      { uid, file: rawFile, fileName: rawFile.name, sizeBytes: rawFile.size, mimeType: rawFile.type, status: 'uploading', percent: 0 },
      ...prev,
    ]);
    await uploadFile({ uid, file: rawFile, fileName: rawFile.name, sizeBytes: rawFile.size, mimeType: rawFile.type, status: 'uploading', percent: 0 });
    // 由自有列表展示状态，不依赖 antd 上传列表。
    onSuccess?.(undefined);
  };

  async function createTask(): Promise<void> {
    if (!selectedJobCode) {
      message.warning('请先选择岗位');
      return;
    }
    if (!batch) {
      message.warning('请先上传至少一份简历以创建批次');
      return;
    }
    if (!idempotencyKeyRef.current) idempotencyKeyRef.current = makeIdempotencyKey();
    const payload: ScreeningTaskCreate = {
      job_code: selectedJobCode,
      job_version_no: versionNo,
      batch_code: batch.batch_code,
      weight_profile_id: 'weights-v1',
      idempotency_key: idempotencyKeyRef.current,
    };
    setTaskCreating(true);
    try {
      const { data } = await apiClient.post<TaskStatusResponse>('/screening-tasks', payload);
      message.success('筛选任务已创建');
      navigate(`/tasks/${data.task_id}`);
    } catch (error) {
      message.error(
        isForbidden(error) ? '无权限创建筛选任务' : apiErrorMessage(error, '筛选任务创建失败，请稍后重试'),
      );
    } finally {
      setTaskCreating(false);
    }
  }

  const successCount = entries.filter((item) => item.status === 'success').length;

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="上传与任务"
        subtitle="创建简历批次、批量上传并发起筛选任务"
      />

      <Alert
        type="info"
        showIcon
        message="当前流程：选择岗位与版本 → 上传简历（自动创建批次）→ 发起筛选。"
        description={'文件接口当前只返回 stored / duplicate，没有解析完成状态；页面显示「已上传（待解析）」，不伪造解析成功。批次创建暂不传 job_id（后端该字段为整数内部 ID）。'}
      />

      <Card title="岗位与版本">
        <Space wrap>
          <Select
            placeholder="选择岗位"
            style={{ width: 360 }}
            options={jobOptions}
            loading={jobsQuery.isLoading}
            value={selectedJobCode || undefined}
            onChange={(value) => setSelectedJobCode(value)}
          />
          <Space>
            <Typography.Text>JD 版本</Typography.Text>
            <InputNumber min={1} value={versionNo} onChange={(value) => setVersionNo(value ?? 1)} />
          </Space>
          <Typography.Text type="secondary">权重配置固定为 weights-v1</Typography.Text>
        </Space>
        {jobsQuery.isError && (
          <div style={{ marginTop: 12 }}>
            <ErrorState
              message="岗位列表加载失败，请选择岗位前先确认登录状态。"
              onRetry={() => void jobsQuery.refetch()}
            />
          </div>
        )}
      </Card>

      <Card title="上传简历">
        {batch && (
          <Alert
            type="success"
            showIcon
            style={{ marginBottom: 16 }}
            message={`批次已创建：${batch.batch_code}（id=${batch.id}，状态 ${batch.status}）`}
          />
        )}
        <Dragger
          name="file"
          customRequest={customRequest}
          multiple
          accept=".pdf,.docx,.md"
          showUploadList={false}
        >
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text">点击或拖拽 PDF、DOCX、Markdown 简历到这里</p>
          <p className="ant-upload-hint">单文件最大 20 MB；同一批次文件共用 batch_id。</p>
        </Dragger>
      </Card>

      {entries.length > 0 && (
        <Card title={`上传结果（成功 ${successCount} / ${entries.length}）`}>
          <List
            dataSource={entries}
            renderItem={(entry) => (
              <List.Item
                actions={
                  entry.status === 'error'
                    ? [
                        <Button key="retry" type="link" onClick={() => void uploadFile(entry)}>
                          重试
                        </Button>,
                      ]
                    : undefined
                }
              >
                <List.Item.Meta
                  title={
                    <Space wrap>
                      <Typography.Text strong>{entry.fileName}</Typography.Text>
                      <Tag color={entry.status === 'success' ? 'green' : entry.status === 'error' ? 'red' : 'processing'}>
                        {entry.status === 'success' ? '已上传（待解析）' : entry.status === 'error' ? '上传失败' : `上传中 ${entry.percent}%`}
                      </Tag>
                      {entry.response?.duplicate && <Tag color="orange">重复文件</Tag>}
                    </Space>
                  }
                  description={
                    <Space direction="vertical" size={0}>
                      <Typography.Text type="secondary">
                        {entry.mimeType || '未知类型'} · {formatBytes(entry.sizeBytes)}
                      </Typography.Text>
                      {entry.error && <Typography.Text type="danger">{entry.error}</Typography.Text>}
                      {entry.response && (
                        <>
                          <Typography.Text type="secondary">file_id：{entry.response.file_id}</Typography.Text>
                          <Typography.Text type="secondary">batch_code：{entry.response.batch_code}</Typography.Text>
                          <Typography.Text type="secondary">status：{entry.response.status}</Typography.Text>
                        </>
                      )}
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        </Card>
      )}

      <Card title="发起筛选">
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Typography.Text type="secondary">
            使用所选岗位的 v{versionNo} 版本与批次 {batch?.batch_code ?? '（尚未创建）'} 创建任务；
            提交使用稳定幂等键防止重复创建。任务创建后跳转到任务详情页查看进度。
          </Typography.Text>
          <Button
            type="primary"
            loading={taskCreating}
            disabled={!selectedJobCode || !batch}
            onClick={() => void createTask()}
          >
            创建筛选任务
          </Button>
        </Space>
      </Card>
    </Space>
  );
}
