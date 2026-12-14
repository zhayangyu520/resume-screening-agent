import { Button, Card, Space, Table, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../api/client';
import type { JobSummary } from '../api/types';

export default function JobsPage() {
  const { data, isLoading } = useQuery({
    queryKey: ['jobs'],
    queryFn: async () => (await apiClient.get<JobSummary[]>('/jobs')).data,
  });

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }}>
        <div>
          <Typography.Title level={2}>岗位管理</Typography.Title>
          <Typography.Text type="secondary">管理 JD、硬性条件和岗位版本。</Typography.Text>
        </div>
        <Button type="primary">新建岗位</Button>
      </Space>
      <Card>
        <Table
          rowKey="job_id"
          loading={isLoading}
          dataSource={data}
          columns={[
            { title: '岗位编号', dataIndex: 'job_id' },
            { title: '岗位名称', dataIndex: 'title' },
            { title: '版本', dataIndex: 'latest_version' },
            { title: '创建人', dataIndex: 'created_by' },
            { title: '更新时间', dataIndex: 'updated_at' },
            { title: '操作', render: () => <Button type="link">查看 JD</Button> },
          ]}
        />
      </Card>
    </Space>
  );
}
