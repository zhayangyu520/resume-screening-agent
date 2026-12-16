import { redact } from './privacy';

export function ChatMessage({ role, content }: { role: string; content: string }) {
  if (role !== 'user' && role !== 'assistant') return null;
  const user = role === 'user';
  return <div className={'agent-message ' + (user ? 'user' : 'agent')}>
    <strong>{user ? '你' : '招聘助手'}</strong>
    <span style={{ whiteSpace: 'pre-wrap' }}>{redact(content)}</span>
  </div>;
}
