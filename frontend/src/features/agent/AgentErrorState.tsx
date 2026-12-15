import { Alert, Button } from 'antd';
import { redact } from './ChatMessage';

export function AgentErrorState({ error, refresh }: { error: string; refresh: () => void }) {
  return <Alert type="error" showIcon message={redact(error)}
    action={<Button size="small" onClick={refresh}>刷新会话</Button>} />;
}
