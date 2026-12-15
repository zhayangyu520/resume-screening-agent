import { useState } from 'react';
import { Button } from 'antd';
import { apiClient } from '../../api/client';
import type { AgentThreadDetail } from '../../api/types';
import { ChatMessage } from './ChatMessage';

export function PreviousMessages({ id, index }: { id: string; index: number }) {
  const [messages, setMessages] = useState<AgentThreadDetail['messages']>();
  const [failed, setFailed] = useState(false);
  async function load() {
    setFailed(false);
    try {
      const { data } = await apiClient.get<AgentThreadDetail>('/agent/threads/' + encodeURIComponent(id),
        { params: { message_limit: 200, tool_limit: 1 } });
      setMessages(data.messages);
    } catch { setFailed(true); }
  }
  return <details onToggle={e => { if (e.currentTarget.open && !messages) void load(); }}>
    <summary>历史对话 {index} · 只读</summary>
    {failed ? <Button size="small" onClick={load}>重新读取历史</Button> :
      !messages ? '读取中…' : !messages.length ? '没有历史消息' :
        messages.map(m => <ChatMessage key={m.message_code} role={m.role} content={m.content} />)}
  </details>;
}
