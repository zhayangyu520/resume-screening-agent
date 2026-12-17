/**
 * 筛选结果页面：真实调用 GET /screening-tasks/{task_id}/results。
 * 只按后端 eligibility 分组到三个 Tab，不重算分数、不改变后端返回顺序、不伪造姓名。
 * 支持导出 CSV/JSON/PDF，导出内容与后端任务快照一致；详情页跳转携带 task_code。
 */

import { useQuery } from '@tanstack/react-query';
import { Alert, Button, Card, Space, Table, Tabs, Typography, message } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useMemo, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { exportScreeningTask, getScreeningTask, type TaskExportFormat } from '../api/tasks';
import { apiErrorMessage } from '../api/types';
import type { Eligibility, ResultsResponse, ScreeningResult } from '../api/types';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';
import StatusTag from '../components/StatusTag';

const TAB_ITEMS: { key: Eligibility; label: string }[] = [
  { key: 'eligible', label: '主排序' },
  { key: 'review_required', label: '待人工确认' },
  { key: 'rejected', label: '不匹配' },
];

/** 结果页只展示后端确定的排名和状态，不在前端重算分数或改变默认排序。 */
export default function ResultsPage() {
  const { taskId } = useParams<{ taskId: string }>();
  const navigate = useNavigate();
  const [exporting, setExporting] = useState<TaskExportFormat | null>(null);

  const query = useQuery({
    queryKey: ['results', taskId],
    queryFn: async () =>
      (await apiClient.get<ResultsResponse>(`/screening-tasks/${taskId}/results`)).data,
    enabled: Boolean(taskId),
  });
  // 结果页同时读取任务详情，展示本次结果冻结的岗位/JD 版本，不跟随岗位最新版本变化。
  const taskQuery = useQuery({
    queryKey: ['screening-task', taskId],
    queryFn: () => getScreeningTask(taskId!),
    enabled: Boolean(taskId),
    retry: false,
  });

  async function handleExport(format: TaskExportFormat) {
    if (!taskId) return;
    setExporting(format);
    try {
      const fileName = await exportScreeningTask(taskId, format);
      message.success(`已开始下载：${fileName}`);
    } catch (error) {
      message.error(apiErrorMessage(error, '结果导出失败，请稍后重试。'));
    } finally {
      setExporting(null);
    }
  }

  /** 按后端 eligibility 分组，保留 items 中的原始顺序。 */
  const grouped = useMemo(() => {
    const buckets: Record<Eligibility, ScreeningResult[]> = {
      eligible: [],
      review_required: [],
      rejected: [],
    };
    (query.data?.items ?? []).forEach((item) => {
      if (item.eligibility in buckets) buckets[item.eligibility].push(item);
    });
    return buckets;
  }, [query.data]);

  if (query.isLoading) return <LoadingState tip="正在加载筛选结果…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, '结果加载失败，请确认任务是否已完成或稍后重试。')}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const screeningTask = taskQuery.data;
  const jobLabel = screeningTask
    ? `${screeningTask.job_title}（${screeningTask.job_code} · JD v${screeningTask.job_version_no}）`
    : '岗位/JD 信息加载中…';

  const columns: ColumnsType<ScreeningResult> = [
    { title: '候选人编号', dataIndex: 'candidate_code', width: 150 },
    { title: '筛选结果', dataIndex: 'result_id', width: 140 },
    {
      title: '筛选岗位 / JD版本',
      key: 'job_version',
      width: 240,
      render: () => screeningTask ? (
        <Space direction="vertical" size={0}>
          <Typography.Text>{screeningTask.job_title}</Typography.Text>
          <Typography.Text type="secondary">
            {screeningTask.job_code} · JD v{screeningTask.job_version_no}
          </Typography.Text>
        </Space>
      ) : '-',
    },
    { title: '总分', render: (_, row) => row.scores?.total_score?.toFixed(1) ?? '-', width: 90 },
    { title: '技能分', render: (_, row) => row.scores?.skill_score?.toFixed(1) ?? '-', width: 90 },
    { title: '经验分', render: (_, row) => row.scores?.experience_score?.toFixed(1) ?? '-', width: 90 },
    { title: '项目分', render: (_, row) => row.scores?.project_score?.toFixed(1) ?? '-', width: 90 },
    {
      title: '证据覆盖率',
      dataIndex: 'evidence_coverage',
      render: (value: number) => `${Math.round((value ?? 0) * 100)}%`,
      width: 110,
    },
    {
      title: '系统状态',
      dataIndex: 'eligibility',
      render: (value: Eligibility) => <StatusTag status={value} />,
      width: 120,
    },
    {
      title: '人工处置',
      dataIndex: 'human_disposition',
      render: (value: string) => <StatusTag status={value} />,
      width: 120,
    },
    {
      title: '操作',
      key: 'action',
      width: 100,
      render: (_, row) => (
        <Button
          type="link"
          onClick={() => navigate(`/candidates/${row.candidate_code}?task_code=${taskId}&result_id=${row.result_id}`)}
        >
          查看详情
        </Button>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="筛选结果"
        subtitle={`任务 ${taskId} · ${jobLabel} · 共 ${query.data.total ?? query.data.items.length} 人（顺序由后端确定）`}
        extra={
          <Space wrap>
            <Button
              loading={exporting === 'csv'}
              disabled={exporting !== null && exporting !== 'csv'}
              onClick={() => void handleExport('csv')}
            >
              导出 CSV
            </Button>
            <Button
              loading={exporting === 'json'}
              disabled={exporting !== null && exporting !== 'json'}
              onClick={() => void handleExport('json')}
            >
              导出 JSON
            </Button>
            <Button
              type="primary"
              loading={exporting === 'pdf'}
              disabled={exporting !== null && exporting !== 'pdf'}
              onClick={() => void handleExport('pdf')}
            >
              导出 PDF
            </Button>
          </Space>
        }
      />

      {taskQuery.isError && <Alert
        type="warning"
        showIcon
        message="岗位/JD 信息加载失败，结果列表仍可查看。"
      />}

      <Alert
        type="info"
        showIcon
        message="结果按后端排序展示；分数、证据覆盖率和状态均来自后端，页面不重新计算。"
        description="当前接口没有姓名或掩码姓名字段，因此只显示候选人业务编码；支持导出 CSV/JSON/PDF，导出内容与当前任务快照一致，不含敏感联系方式。"
      />

      <Card>
        <Tabs
          items={TAB_ITEMS.map((tab) => ({
            key: tab.key,
            label: `${tab.label}（${grouped[tab.key].length}）`,
            children: grouped[tab.key].length ? (
              <Table<ScreeningResult>
                rowKey="result_id"
                dataSource={grouped[tab.key]}
                columns={columns}
                pagination={{ pageSize: 20, showSizeChanger: true }}
                size="middle"
                scroll={{ x: 1350 }}
              />
            ) : (
              <EmptyState description={`当前分类下暂无候选人（${tab.label}）`} />
            ),
          }))}
        />
      </Card>

      <Typography.Text type="secondary">
        数据来自 GET /screening-tasks/{'{task_id}'}/results；点击候选人进入详情时携带 task_code。
      </Typography.Text>
    </Space>
  );
}
