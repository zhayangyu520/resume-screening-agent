/**
 * 审计与管理页：读取真实 GET /audit-logs，不再使用硬编码演示时间线。
 * recruiter 无权查看，直接访问会被路由到 403。
 */

import { Alert, Card, Space, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../api/session';
import { apiErrorMessage } from '../api/types';
import type { AuditLogEvent, AuditLogPage } from '../api/types';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';

export default function AuditPage() {
  const { currentUser } = useAuth();
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ['audit-logs', page],
    enabled: currentUser?.role !== 'recruiter',
    queryFn: async () =>
      (
        await apiClient.get<AuditLogPage>('/audit-logs', {
          params: { page, page_size: 20 },
        })
      ).data,
  });

  if (currentUser?.role === 'recruiter') {
    return <Navigate to="/403" replace />;
  }
  if (query.isLoading) return <LoadingState tip="正在加载审计日志…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, '审计日志加载失败，请稍后重试。')}
        onRetry={() => void query.refetch()}
      />
    );
  }

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader title="审计与管理" subtitle="来自 GET /audit-logs 的真实审计事件" />
      <Alert
        type="info"
        showIcon
        message="只展示脱敏审计摘要，不展示 Token、密码或完整联系方式。"
      />
      <Card>
        <Table<AuditLogEvent>
          rowKey="id"
          dataSource={query.data.items}
          locale={{ emptyText: '暂无审计记录' }}
          pagination={{
            current: page,
            total: query.data.total,
            pageSize: query.data.page_size,
            showSizeChanger: false,
            onChange: setPage,
          }}
          columns={[
            { title: '时间', dataIndex: 'created_at', width: 190 },
            {
              title: '动作',
              dataIndex: 'action',
              render: (value: string) => <Tag>{value}</Tag>,
              width: 230,
            },
            { title: '任务', dataIndex: 'task_code', render: (value) => value ?? '—', width: 170 },
            {
              title: '对象',
              render: (_, row) => (
                <Typography.Text type="secondary">
                  {row.entity_type ?? '—'} {row.entity_id ?? ''}
                </Typography.Text>
              ),
            },
            {
              title: '操作人',
              render: (_, row) => row.actor_username ?? (row.actor_id != null ? `#${row.actor_id}` : '—'),
              width: 120,
            },
            { title: 'Trace', dataIndex: 'trace_id', render: (value) => value ?? '—', width: 210 },
          ]}
        />
      </Card>
    </Space>
  );
}
