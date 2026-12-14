/**
 * 任务详情页面骨架：展示任务编号、状态、简历数量、模型版本和规则版本。
 */

import { Card, Descriptions, Progress, Space, Tag, Typography } from 'antd';
import { useParams } from 'react-router-dom';

export default function TaskPage() {
  const { taskId } = useParams();
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Typography.Title level={2}>筛选任务</Typography.Title>
      <Card>
        <Descriptions column={2} bordered>
          <Descriptions.Item label="任务编号">{taskId}</Descriptions.Item>
          <Descriptions.Item label="状态"><Tag color="green">已完成</Tag></Descriptions.Item>
          <Descriptions.Item label="岗位">Java 后端开发工程师</Descriptions.Item>
          <Descriptions.Item label="简历数量">20</Descriptions.Item>
          <Descriptions.Item label="模型版本">deepseek-chat</Descriptions.Item>
          <Descriptions.Item label="规则版本">rules-v1</Descriptions.Item>
        </Descriptions>
        <Progress percent={100} status="success" style={{ marginTop: 24 }} />
      </Card>
    </Space>
  );
}
