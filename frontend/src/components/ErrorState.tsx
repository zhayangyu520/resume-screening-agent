/**
 * 通用错误态：展示可读错误文案与重试入口；禁止在文案中输出 Token 等敏感信息。
 */

import { Button, Card, Result, Typography } from 'antd';

interface ErrorStateProps {
  message?: string;
  onRetry?: () => void;
}

export default function ErrorState({ message = '数据加载失败，请稍后重试。', onRetry }: ErrorStateProps) {
  return (
    <Card className="state-placeholder">
      <Result
        status="error"
        title="加载失败"
        subTitle={<Typography.Text type="secondary">{message}</Typography.Text>}
        extra={onRetry ? <Button type="primary" onClick={onRetry}>重试</Button> : undefined}
      />
    </Card>
  );
}
