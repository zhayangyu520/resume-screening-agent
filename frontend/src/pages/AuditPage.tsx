/**
 * 审计页面骨架：展示任务、解析、筛选和 Agent 操作时间线。
 */

import { Card, Space, Timeline, Typography } from 'antd';

export default function AuditPage() {
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Typography.Title level={2}>审计与管理</Typography.Title>
      <Card>
        <Timeline
          items={[
            { children: '任务 TASK-20261214-001 创建，模型 deepseek-chat，规则 rules-v1。' },
            { children: '简历解析完成，20 份中 18 份成功，2 份待重试。' },
            { children: '筛选完成：主排序 12、待确认 3、不匹配 5。' },
            { children: 'Agent 请求生成前 3 名面试题，等待人工确认。' },
          ]}
        />
      </Card>
    </Space>
  );
}
