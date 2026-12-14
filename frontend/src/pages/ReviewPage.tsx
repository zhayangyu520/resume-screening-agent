/**
 * 人工复核页面骨架：展示待确认候选人和异常类型，后续接入真实复核操作。
 */

import { Card, Space, Table, Tag, Typography } from 'antd';

export default function ReviewPage() {
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Typography.Title level={2}>人工复核工作台</Typography.Title>
      <Card>
        <Table
          pagination={false}
          dataSource={[
            { key: '1', candidate: 'CAND-7F3A', reason: '证书缺失', priority: '中' },
            { key: '2', candidate: 'CAND-2C90', reason: '学历信息未知', priority: '高' },
          ]}
          columns={[
            { title: '候选人', dataIndex: 'candidate' },
            { title: '异常类型', dataIndex: 'reason' },
            { title: '优先级', dataIndex: 'priority', render: (value) => <Tag color={value === '高' ? 'red' : 'orange'}>{value}</Tag> },
          ]}
        />
      </Card>
    </Space>
  );
}
