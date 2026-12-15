/**
 * 路由守卫：未登录访问业务页面时跳转 /login。
 *
 * 登录态恢复：若 sessionStorage 中有 access_token 但尚未取到 currentUser（例如 F5 刷新），
 * 先调用 /auth/me 恢复用户，恢复完成前显示加载态，避免误判为未登录。
 */

import { Spin } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { restoreSession } from '../api/auth';
import { useAuth } from '../api/session';

export default function AuthGuard() {
  const { accessToken, currentUser } = useAuth();
  // 每次挂载（含 F5 刷新）都调用一次 /auth/me 恢复登录态，避免只信任本地缓存。
  const [restoring, setRestoring] = useState(Boolean(accessToken));
  const restored = useRef(false);

  useEffect(() => {
    if (restored.current) return;
    restored.current = true;
    if (!accessToken) {
      setRestoring(false);
      return;
    }
    void restoreSession().finally(() => setRestoring(false));
  }, [accessToken]);

  if (!accessToken) {
    return <Navigate to="/login" replace />;
  }

  if (restoring || !currentUser) {
    return (
      <div className="auth-restoring">
        <Spin tip="正在恢复登录状态…" />
      </div>
    );
  }

  return <Outlet />;
}
