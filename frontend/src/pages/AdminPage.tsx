/**
 * 管理页占位：/admin 作为「审计与管理」入口的别名，跳转到现有审计页。
 * 后端审计接口已存在，具体管理功能不属于 WP-06 骨架范围。
 */

import { Navigate } from 'react-router-dom';

export default function AdminPage() {
  return <Navigate to="/audit" replace />;
}
