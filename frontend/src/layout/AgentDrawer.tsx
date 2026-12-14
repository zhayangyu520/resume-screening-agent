/**
 * Agent 侧边抽屉：展示上下文、对话、工具名称、写操作确认提示，并调用 Agent mock 接口。
 */

import { RobotOutlined, SendOutlined } from '@ant-design/icons';
import { Alert, Button, Drawer, Input, Space, Tag, Typography } from 'antd';
import { useState } from 'react';
import { apiClient } from '../api/client';
import type { AgentResponse } from '../api/types';

interface Message {
  role: 'user' | 'agent';
  text: string;
  tool?: string;
  needsConfirmation?: boolean;
}

/** Agent 侧栏组件：对话和工具轨迹都只是调用后端 API，不在前端执行规则。 */
export default function AgentDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  // 输入框、发送状态和消息列表仅属于当前页面会话，不作为跨会话长期记忆。
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<Message[]>([
    { role: 'agent', text: '我可以帮你发起筛选、查询排名、解释候选人或生成面试题。' },
  ]);

  // 发送消息后调用后端 Agent 接口，并把返回的意图、工具名和确认标记展示给用户。
  const send = async () => {
    const text = input.trim();
    if (!text || loading) return;
    setMessages((prev) => [...prev, { role: 'user', text }]);
    setInput('');
    setLoading(true);
    try {
      const { data } = await apiClient.post<AgentResponse>('/agent/threads/THREAD-DEMO/messages', {
        message: text,
        context: {},
      });
      setMessages((prev) => [
        ...prev,
        { role: 'agent', text: data.answer, tool: data.tool_name, needsConfirmation: data.requires_confirmation },
      ]);
    } catch {
      setMessages((prev) => [...prev, { role: 'agent', text: 'Agent 服务暂时不可用，请稍后重试。' }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Drawer
      title={<Space><RobotOutlined />招聘 Copilot</Space>}
      width={420}
      open={open}
      onClose={onClose}
      styles={{ body: { display: 'flex', flexDirection: 'column', gap: 12 } }}
    >
      <Space wrap>
        <Tag color="blue">当前岗位：JOB-001</Tag>
        <Tag>当前任务：TASK-20261214-001</Tag>
      </Space>
      <div className="agent-messages">
        {messages.map((message, index) => (
          <div key={`${message.role}-${index}`} className={`agent-message ${message.role}`}>
            <Typography.Text strong>{message.role === 'user' ? '你' : 'Agent'}</Typography.Text>
            <div>{message.text}</div>
            {message.tool && <Tag color="processing">工具：{message.tool}</Tag>}
            {message.needsConfirmation && <Alert type="warning" showIcon message="此操作需要人工确认后执行" />}
          </div>
        ))}
      </div>
      <Space.Compact style={{ width: '100%' }}>
        <Input.TextArea
          value={input}
          onChange={(event) => setInput(event.target.value)}
          autoSize={{ minRows: 2, maxRows: 4 }}
          placeholder="例如：帮我用 Java 岗位筛选这批简历"
          onPressEnter={(event) => {
            if (!event.shiftKey) {
              event.preventDefault();
              void send();
            }
          }}
        />
        <Button type="primary" icon={<SendOutlined />} loading={loading} onClick={() => void send()}>
          发送
        </Button>
      </Space.Compact>
    </Drawer>
  );
}
