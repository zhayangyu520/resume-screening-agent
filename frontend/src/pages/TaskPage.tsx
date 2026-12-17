/**
 * 任务详情页：真实读取 GET /screening-tasks/{task_id}，用轮询跟踪进度。
 * 当前后端没有任务 SSE 接口，因此使用轮询：queued/running/waiting_review 每 3 秒刷新，
 * 进入终态后停止。progress 是 0–1 小数，展示时乘以 100。
 * queued/running 可取消，completed_with_errors 可仅重试失败文件。
 */

import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Progress,
  Space,
  Typography,
  message,
} from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { cancelScreeningTask, retryFailedScreeningTask } from '../api/tasks';
import { apiErrorMessage } from '../api/types';
import type { TaskStatus, TaskStatusResponse } from '../api/types';
import ConfirmationDialog from '../components/ConfirmationDialog';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';
import StatusTag from '../components/StatusTag';

/** 终态：进入后停止轮询。 */
const TERMINAL_STATUSES: TaskStatus[] = [
  'completed',
  'completed_with_errors',
  'failed',
  'cancelled',
];
const POLL_INTERVAL_MS = 3000;

export default function TaskPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [polling, setPolling] = useState(true);
  const [pendingAction, setPendingAction] = useState<'cancel' | 'retry' | null>(null);
  const [actionLoading, setActionLoading] = useState(false);

  const query = useQuery({
    queryKey: ['task', taskId],
    queryFn: async () => (await apiClient.get<TaskStatusResponse>(`/screening-tasks/${taskId}`)).data,
    enabled: Boolean(taskId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return polling && status && !TERMINAL_STATUSES.includes(status) ? POLL_INTERVAL_MS : false;
    },
  });

  useEffect(() => {
    if (query.data) {
      setPolling(!TERMINAL_STATUSES.includes(query.data.status));
    }
  }, [query.data?.status]);

  async function confirmAction() {
    if (!pendingAction || !taskId) return;
    setActionLoading(true);
    try {
      if (pendingAction === 'cancel') {
        await cancelScreeningTask(taskId);
        message.success('任务已取消');
      } else {
        await retryFailedScreeningTask(taskId);
        message.success('失败文件已重新排队');
      }
      setPendingAction(null);
      await queryClient.invalidateQueries({ queryKey: ['task', taskId] });
      await query.refetch();
    } catch (error) {
      message.error(
        apiErrorMessage(
          error,
          pendingAction === 'cancel' ? '任务取消失败，请稍后重试。' : '失败文件重试失败，请稍后重试。',
        ),
      );
    } finally {
      setActionLoading(false);
    }
  }

  if (query.isLoading) return <LoadingState tip="正在加载任务状态…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message="任务加载失败，请确认任务编号是否正确或稍后重试。"
        onRetry={() => void query.refetch()}
      />
    );
  }

  const task = query.data;
  const percent = Math.round((task.progress ?? 0) * 100);
  const isTerminal = TERMINAL_STATUSES.includes(task.status);
  const canViewResults = task.status === 'completed' || task.status === 'completed_with_errors';
  const canCancel = task.status === 'queued' || task.status === 'running';
  const canRetryFailed = task.status === 'completed_with_errors';

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="筛选任务"
        subtitle={`任务编号：${task.task_id}`}
        extra={<StatusTag status={task.status} />}
      />

      <Card>
        <Typography.Text strong>任务进度</Typography.Text>
        <Progress
          percent={percent}
          status={task.status === 'failed' ? 'exception' : task.status === 'completed' ? 'success' : 'active'}
          style={{ marginTop: 12 }}
        />
        <Typography.Text type="secondary">
          {isTerminal ? '任务已结束，轮询已停止。' : `任务进行中，每 ${POLL_INTERVAL_MS / 1000} 秒自动刷新一次。`}
        </Typography.Text>
        {task.error_message && (
          <Alert
            type="error"
            showIcon
            style={{ marginTop: 16 }}
            message="任务错误信息"
            description={task.error_message}
          />
        )}
      </Card>

      <Card title="任务信息">
        <Descriptions column={2} bordered size="small">
          <Descriptions.Item label="任务编号">{task.task_id}</Descriptions.Item>
          <Descriptions.Item label="当前状态"><StatusTag status={task.status} /></Descriptions.Item>
          <Descriptions.Item label="创建时间">{task.created_at}</Descriptions.Item>
          <Descriptions.Item label="更新时间">{task.updated_at}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card title="版本快照">
        <Descriptions column={2} bordered size="small">
          <Descriptions.Item label="岗位版本">{task.snapshot.job_version_id}</Descriptions.Item>
          <Descriptions.Item label="简历批次">{task.snapshot.resume_batch_id}</Descriptions.Item>
          <Descriptions.Item label="模型版本">{task.snapshot.model_version}</Descriptions.Item>
          <Descriptions.Item label="Prompt 版本">{task.snapshot.prompt_version}</Descriptions.Item>
          <Descriptions.Item label="规则版本">{task.snapshot.rule_version}</Descriptions.Item>
          <Descriptions.Item label="权重版本">{task.snapshot.weight_version}</Descriptions.Item>
          <Descriptions.Item label="输入哈希" span={2}>
            <Typography.Text style={{ wordBreak: 'break-all' }}>{task.snapshot.input_hash}</Typography.Text>
          </Descriptions.Item>
        </Descriptions>
      </Card>

      <Card>
        <Space wrap>
          <Button
            type="primary"
            disabled={!canViewResults}
            onClick={() => navigate(`/results/${task.task_id}`)}
          >
            查看筛选结果
          </Button>
          {canRetryFailed && (
            <Button type="primary" onClick={() => setPendingAction('retry')}>
              重试失败文件
            </Button>
          )}
          {canCancel && (
            <Button danger onClick={() => setPendingAction('cancel')}>
              取消任务
            </Button>
          )}
          <Button onClick={() => void query.refetch()}>手动刷新</Button>
          <Typography.Text type="secondary">
            {canViewResults
              ? '任务已完成，可进入结果页查看三分类排序。'
              : '任务尚未完成，结果页入口暂不可用。'}
          </Typography.Text>
        </Space>
      </Card>

      <ConfirmationDialog
        open={pendingAction !== null}
        title={pendingAction === 'cancel' ? '确认取消任务' : '确认重试失败文件'}
        content={
          pendingAction === 'cancel'
            ? `将取消任务 ${task.task_id}。已成功的结果会保留，Worker 不会再写入新的结果。`
            : `将仅重新处理任务 ${task.task_id} 中解析失败的文件；已成功候选人的结果、证据和人工处置保持不变。`
        }
        confirmText={pendingAction === 'cancel' ? '确认取消' : '确认重试'}
        loading={actionLoading}
        onCancel={() => setPendingAction(null)}
        onConfirm={() => void confirmAction()}
      />
    </Space>
  );
}
