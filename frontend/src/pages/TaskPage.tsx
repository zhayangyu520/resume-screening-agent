/**
 * 任务详情页：真实读取 GET /screening-tasks/{task_id}，用轮询跟踪进度。
 * 当前后端没有任务 SSE 接口，因此使用轮询：queued/running/waiting_review 每 3 秒刷新，
 * 进入终态后停止。progress 是 0–1 小数，展示时乘以 100。
 * 当前没有取消任务 API，不显示取消按钮。
 */

import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Progress,
  Space,
  Typography,
} from 'antd';
import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import type { TaskStatus, TaskStatusResponse } from '../api/types';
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
  const [polling, setPolling] = useState(true);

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
    if (query.data && TERMINAL_STATUSES.includes(query.data.status)) {
      setPolling(false);
    }
  }, [query.data?.status]);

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
          <Button onClick={() => void query.refetch()}>手动刷新</Button>
          <Typography.Text type="secondary">
            {canViewResults
              ? '任务已完成，可进入结果页查看三分类排序。'
              : '任务尚未完成，结果页入口暂不可用。'}
          </Typography.Text>
        </Space>
      </Card>
    </Space>
  );
}
