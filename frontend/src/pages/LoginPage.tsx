/**
 * 登录页：独立于 AppLayout，不显示导航与 Agent 侧栏。
 * 演示账号不硬编码在源码中，由 README 提供；登录失败展示后端返回的 detail。
 */

import { LockOutlined, UserOutlined } from '@ant-design/icons';
import { Alert, Button, Card, Form, Input, Typography } from 'antd';
import { useEffect, useState } from 'react';
import { Navigate, useNavigate } from 'react-router-dom';
import { authErrorMessage, login } from '../api/auth';
import { useAuth } from '../api/session';
import type { LoginRequest } from '../api/types';

export default function LoginPage() {
  const navigate = useNavigate();
  const { accessToken, currentUser } = useAuth();
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // 已登录访问 /login 时直接回到工作台。
  useEffect(() => {
    if (accessToken && currentUser) {
      navigate('/dashboard', { replace: true });
    }
  }, [accessToken, currentUser, navigate]);

  const handleSubmit = async (values: LoginRequest) => {
    setError(null);
    setSubmitting(true);
    try {
      await login(values);
      navigate('/dashboard', { replace: true });
    } catch (err) {
      setError(authErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  };

  if (accessToken && currentUser) {
    return <Navigate to="/dashboard" replace />;
  }

  return (
    <div className="login-shell">
      <Card className="login-card" variant="outlined">
        <div className="login-brand">
          <div className="brand-mark">RS</div>
          <div>
            <Typography.Title level={3} style={{ margin: 0 }}>
              智能招聘助手
            </Typography.Title>
            <Typography.Text type="secondary">Resume Screening Agent</Typography.Text>
          </div>
        </div>

        <Typography.Paragraph type="secondary">
          请使用招聘人员、审核人员或管理员账号登录。演示账号见项目 README。
        </Typography.Paragraph>

        {error && (
          <Alert
            type="error"
            showIcon
            message={error}
            style={{ marginBottom: 16 }}
          />
        )}

        <Form<LoginRequest> layout="vertical" onFinish={handleSubmit} requiredMark={false}>
          <Form.Item
            label="用户名"
            name="username"
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input prefix={<UserOutlined />} autoComplete="username" placeholder="请输入用户名" />
          </Form.Item>
          <Form.Item
            label="密码"
            name="password"
            rules={[{ required: true, message: '请输入密码' }]}
          >
            <Input.Password
              prefix={<LockOutlined />}
              autoComplete="current-password"
              placeholder="请输入密码"
            />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
