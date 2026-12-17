/**
 * 筛选结果入口：读取真实任务列表，再进入指定任务的结果页。
 * 不再使用硬编码 mock 任务编号。
 */

import { useQuery } from '@tanstack/react-query';
import { Button, Card, Space, Table, Typography } from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { listScreeningTasks } from '../api/tasks';
import { apiErrorMessage } from '../api/types';
import type { ScreeningTaskListItem } from '../api/types';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';
import StatusTag from '../components/StatusTag';

const VIEWABLE_STATUSES = ['completed', 'completed_with_errors'];

export default function ResultsIndexPage() {
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ['screening-tasks', page],
    queryFn: () => listScreeningTasks({ page, page_size: 20 }),
  });

  if (query.isLoading) return <LoadingState tip="正在加载筛选任务…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, '筛选任务列表加载失败，请稍后重试。')}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const columns: ColumnsType<ScreeningTaskListItem> = [
    { title: '任务编号', dataIndex: 'task_id', width: 180 },
    {
      title: '岗位',
      render: (_, row) => (
        <Space direction="vertical" size={0}>
          <Typography.Text>{row.job_title}</Typography.Text>
          <Typography.Text type="secondary">
            {row.job_code} · v{row.job_version_no}
          </Typography.Text>
        </Space>
      ),
    },
    { title: '复用批次', dataIndex: 'batch_code', width: 180 },
    { title: '状态', dataIndex: 'status', render: (value) => <StatusTag status={value} />, width: 110 },
    { title: '结果数', dataIndex: 'result_count', width: 80 },
    { title: '创建时间', dataIndex: 'created_at', width: 190 },
    {
      title: '操作',
      key: 'action',
      width: 110,
      render: (_, row) => (
        <Button
          type="link"
          onClick={() =>
            navigate(VIEWABLE_STATUSES.includes(row.status) ? `/results/${row.task_id}` : `/tasks/${row.task_id}`)
          }
        >
          {VIEWABLE_STATUSES.includes(row.status) ? '查看结果' : '查看任务'}
        </Button>
      ),
    },
  ];

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader title="筛选结果" subtitle="选择真实筛选任务查看结果和证据" />
      <Card title="筛选任务">
        {query.data.items.length ? (
          <Table<ScreeningTaskListItem>
            rowKey="task_id"
            dataSource={query.data.items}
            columns={columns}
            pagination={{
              current: page,
              total: query.data.total,
              pageSize: query.data.page_size,
              showSizeChanger: false,
              onChange: setPage,
            }}
          />
        ) : (
          <EmptyState description="暂无筛选任务，请先到“上传与任务”创建任务。" />
        )}
      </Card>
    </Space>
  );
}
