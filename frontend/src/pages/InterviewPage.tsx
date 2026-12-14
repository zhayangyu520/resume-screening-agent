import { Card, Space, Tabs, Typography } from 'antd';

export default function InterviewPage() {
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Typography.Title level={2}>面试工作台</Typography.Title>
      <Card>
        <Tabs
          items={[
            { key: 'project', label: '项目深挖题', children: <Typography.Paragraph>请介绍订单系统中你负责的接口设计、数据一致性和性能优化。</Typography.Paragraph> },
            { key: 'skill', label: '技能验证题', children: <Typography.Paragraph>Spring Boot 中事务失效的常见场景有哪些？</Typography.Paragraph> },
            { key: 'scenario', label: '场景题', children: <Typography.Paragraph>如果订单峰值流量增长 10 倍，你会如何排查和优化？</Typography.Paragraph> },
          ]}
        />
      </Card>
    </Space>
  );
}
