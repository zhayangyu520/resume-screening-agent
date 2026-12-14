/**
 * 候选人详情页骨架：展示状态、分数拆解、匹配亮点和待核验项。
 */

import { Card, Descriptions, Progress, Space, Tag, Typography } from 'antd';
import { useParams } from 'react-router-dom';

export default function CandidatePage() {
  const { candidateCode } = useParams();
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={2}>候选人详情</Typography.Title>
        <Typography.Text type="secondary">{candidateCode} · 掩码姓名 · 原文证据优先展示</Typography.Text>
      </div>
      <Card title="总览">
        <Descriptions column={2} bordered>
          <Descriptions.Item label="系统状态"><Tag color="green">主排序</Tag></Descriptions.Item>
          <Descriptions.Item label="人工处置"><Tag>未处理</Tag></Descriptions.Item>
          <Descriptions.Item label="总分">82.4</Descriptions.Item>
          <Descriptions.Item label="证据覆盖率">90%</Descriptions.Item>
        </Descriptions>
      </Card>
      <Card title="分数拆解">
        <Space direction="vertical" style={{ width: '100%' }}>
          <span>技能匹配 82</span><Progress percent={82} />
          <span>经验相关性 76</span><Progress percent={76} />
          <span>项目相关性 88</span><Progress percent={88} />
        </Space>
      </Card>
      <Card title="匹配亮点与待核验项">
        <Typography.Paragraph>亮点：Java、Spring Boot 直接命中，订单系统项目与岗位方向相关。</Typography.Paragraph>
        <Typography.Paragraph type="warning">待核验：MySQL 有技能声明，但项目证据不足。</Typography.Paragraph>
      </Card>
    </Space>
  );
}
