/**
 * 统一错误页：403 无权限、404 页面不存在、500 服务异常。
 * 放在 AuthGuard 之后，保证错误页本身也受登录保护。
 */

import { Button, Card, Result } from 'antd';
import { useNavigate } from 'react-router-dom';

function ErrorLayout({ status, title, subTitle }: { status: '403' | '404' | '500'; title: string; subTitle: string }) {
  const navigate = useNavigate();
  return (
    <Card className="state-placeholder">
      <Result
        status={status}
        title={title}
        subTitle={subTitle}
        extra={
          <Button type="primary" onClick={() => navigate('/dashboard', { replace: true })}>
            返回工作台
          </Button>
        }
      />
    </Card>
  );
}

export function ForbiddenPage() {
  return (
    <ErrorLayout
      status="403"
      title="403 无权限"
      subTitle="当前账号没有访问该页面的权限，请联系管理员。"
    />
  );
}

export function NotFoundPage() {
  return (
    <ErrorLayout
      status="404"
      title="404 页面不存在"
      subTitle="你访问的页面不存在或已被移动。"
    />
  );
}

export function ServerErrorPage() {
  return (
    <ErrorLayout
      status="500"
      title="500 服务异常"
      subTitle="服务暂时不可用，请稍后重试。"
    />
  );
}
