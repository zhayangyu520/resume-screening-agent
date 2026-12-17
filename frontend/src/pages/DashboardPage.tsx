/**
 * 工作台页面：展示最近完成任务的结果统计、系统健康和真实最近任务。
 * 统计直接由任务列表与结果接口计算，不使用写死的演示数字。
 */

import { CheckCircleOutlined, ClockCircleOutlined, FileTextOutlined, WarningOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Col, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiClient } from '../api/client';
import { listScreeningTasks } from '../api/tasks';
import { apiErrorMessage } from '../api/types';
import type { ResultsResponse, ScreeningTaskListItem } from '../api/types';
import StatusTag from '../components/StatusTag';

interface HealthResponse {
  status: string;
  environment: string;
  llm_mode: string;
}

const VIEWABLE_STATUSES = ['completed', 'completed_with_errors'];

export default function DashboardPage() {
  const navigate = useNavigate();
  const healthQuery = useQuery({
    queryKey: ['health'],
    queryFn: async () => (await apiClient.get<HealthResponse>('/health/ready')).data,
  });
  const tasksQuery = useQuery({
    queryKey: ['dashboard-tasks'],
    queryFn: () => listScreeningTasks({ page: 1, page_size: 20 }),
  });
  const latestCompleted = useMemo(
    () => tasksQuery.data?.items.find((task) => VIEWABLE_STATUSES.includes(task.status)),
    [tasksQuery.data],
  );
  const resultsQuery = useQuery({
    queryKey: ['dashboard-results', latestCompleted?.task_id],
    enabled: Boolean(latestCompleted),
    queryFn: async () =>
      (
        await apiClient.get<ResultsResponse>(
          `/screening-tasks/${latestCompleted!.task_id}/results`,
          { params: { page: 1, page_size: 100 } },
        )
      ).data,
  });

  const stats = useMemo(() => {
    if (!resultsQuery.data) return null;
    return {
      total: resultsQuery.data.total,
      eligible: resultsQuery.data.items.filter((item) => item.eligibility === 'eligible').length,
      review: resultsQuery.data.items.filter((item) => item.eligibility === 'review_required').length,
      rejected: resultsQuery.data.items.filter((item) => item.eligibility === 'rejected').length,
    };
  }, [resultsQuery.data]);

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={2}>工作台</Typography.Title>
        <Typography.Text type="secondary">查看任务进度、待处理事项和系统状态。</Typography.Text>
      </div>
      <Typography.Text type="secondary">
        {latestCompleted
          ? `结果统计来自最近完成任务 ${latestCompleted.task_id}（${latestCompleted.job_title}）`
          : '暂无已完成任务，结果统计暂为空'}
      </Typography.Text>
      <Row gutter={16}>
        <Col span={6}><Card><Statistic title="简历总数" value={stats ? stats.total : '—'} prefix={<FileTextOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="主排序" value={stats ? stats.eligible : '—'} prefix={<CheckCircleOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="待人工确认" value={stats ? stats.review : '—'} prefix={<ClockCircleOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="不匹配" value={stats ? stats.rejected : '—'} prefix={<WarningOutlined />} /></Card></Col>
      </Row>
      <Card title="系统状态">
        <Space wrap>
          <Tag color={healthQuery.data?.status === 'ok' ? 'green' : 'default'}>
            后端：{healthQuery.data?.status ?? '连接中'}
          </Tag>
          <Tag>环境：{healthQuery.data?.environment ?? '-'}</Tag>
          <Tag color="blue">LLM：{healthQuery.data?.llm_mode ?? '-'}</Tag>
        </Space>
      </Card>
      <Card title="最近任务">
        {tasksQuery.isError ? (
          <Alert type="error" showIcon message={apiErrorMessage(tasksQuery.error, '最近任务加载失败')} />
        ) : (
          <Table<ScreeningTaskListItem>
            rowKey="task_id"
            loading={tasksQuery.isLoading}
            pagination={false}
            dataSource={tasksQuery.data?.items.slice(0, 5) ?? []}
            locale={{ emptyText: '暂无筛选任务' }}
            columns={[
              { title: '任务编号', dataIndex: 'task_id' },
              { title: '岗位', dataIndex: 'job_title' },
              { title: '状态', dataIndex: 'status', render: (value) => <StatusTag status={value} /> },
              { title: '结果数', dataIndex: 'result_count' },
              {
                title: '操作',
                render: (_, row) => (
                  <Button
                    type="link"
                    onClick={() =>
                      navigate(
                        VIEWABLE_STATUSES.includes(row.status)
                          ? `/results/${row.task_id}`
                          : `/tasks/${row.task_id}`,
                      )
                    }
                  >
                    查看
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>
    </Space>
  );
}
