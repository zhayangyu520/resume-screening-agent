/**
 * 工作台页面：展示简历数量、筛选状态统计、系统健康和最近任务。
 */

import { CheckCircleOutlined, ClockCircleOutlined, FileTextOutlined, WarningOutlined } from '@ant-design/icons';
import { Card, Col, Row, Space, Statistic, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { apiClient } from '../api/client';

interface HealthResponse {
  status: string;
  environment: string;
  llm_mode: string;
}

export default function DashboardPage() {
  const { data } = useQuery({
    queryKey: ['health'],
    queryFn: async () => (await apiClient.get<HealthResponse>('/health/ready')).data,
  });

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={2}>工作台</Typography.Title>
        <Typography.Text type="secondary">查看任务进度、待处理事项和系统状态。</Typography.Text>
      </div>
      <Row gutter={16}>
        <Col span={6}><Card><Statistic title="简历总数" value={20} prefix={<FileTextOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="主排序" value={12} prefix={<CheckCircleOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="待人工确认" value={3} prefix={<ClockCircleOutlined />} /></Card></Col>
        <Col span={6}><Card><Statistic title="不匹配" value={5} prefix={<WarningOutlined />} /></Card></Col>
      </Row>
      <Card title="系统状态">
        <Space wrap>
          <Tag color="green">后端：{data?.status ?? '连接中'}</Tag>
          <Tag>环境：{data?.environment ?? '-'}</Tag>
          <Tag color="blue">LLM：{data?.llm_mode ?? '-'}</Tag>
        </Space>
      </Card>
      <Card title="最近任务">
        <Table
          pagination={false}
          dataSource={[
            { key: '1', task: 'TASK-20261214-001', job: 'Java 后端开发工程师', status: 'completed', count: 20 },
            { key: '2', task: 'TASK-20261213-004', job: '数据分析师', status: 'waiting_review', count: 16 },
          ]}
          columns={[
            { title: '任务编号', dataIndex: 'task' },
            { title: '岗位', dataIndex: 'job' },
            { title: '状态', dataIndex: 'status', render: (value) => <Tag color={value === 'completed' ? 'green' : 'orange'}>{value}</Tag> },
            { title: '简历数', dataIndex: 'count' },
          ]}
        />
      </Card>
    </Space>
  );
}
