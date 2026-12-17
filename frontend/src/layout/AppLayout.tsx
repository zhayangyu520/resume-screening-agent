/**
 * 后台主布局：提供左侧导航、顶部上下文栏、页面内容区和 Agent 入口。
 *
 * 角色菜单只做前端显示控制：按 currentUser.role 过滤可见菜单项，
 * 不在此处重新实现后端 RBAC 判断，后端接口仍会独立校验权限。
 */

import {
  AuditOutlined,
  DashboardOutlined,
  FileSearchOutlined,
  FormOutlined,
  HomeOutlined,
  LogoutOutlined,
  RobotOutlined,
  TeamOutlined,
  UserOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { Badge, Button, Layout, Menu, Space, Tag, Typography } from 'antd';
import type { MenuProps } from 'antd';
import { useMemo, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { logout } from '../api/auth';
import { getReviewQueue } from '../api/review';
import { useAuth } from '../api/session';
import type { UserRole } from '../api/types';
import AgentDrawer from './AgentDrawer';

const { Header, Sider, Content } = Layout;

/** 菜单项类型，明确为数组以避免可选类型推断。 */
type MenuItem = NonNullable<MenuProps['items']>[number];

/** 角色对应的中文显示名。 */
const ROLE_LABELS: Record<UserRole, string> = {
  recruiter: '招聘人员',
  reviewer: '审核人员',
  admin: '管理员',
};

/** 各角色可见菜单 key；admin 包含全部菜单。 */
const MENU_KEYS_BY_ROLE: Record<UserRole, string[]> = {
  recruiter: ['/dashboard', '/jobs', '/uploads', '/results', '/review', '/interview'],
  reviewer: ['/dashboard', '/results', '/review', '/interview'],
  admin: ['/dashboard', '/jobs', '/uploads', '/results', '/review', '/interview', '/admin', '/audit'],
};

/** 结果菜单指向 mock 任务，与既有骨架保持一致。 */
const allItems: MenuItem[] = [
  { key: '/dashboard', icon: <DashboardOutlined />, label: '工作台' },
  { key: '/jobs', icon: <FormOutlined />, label: '岗位管理' },
  { key: '/uploads', icon: <UploadOutlined />, label: '上传与任务' },
  { key: '/results', icon: <FileSearchOutlined />, label: '筛选结果' },
  { key: '/review', icon: <TeamOutlined />, label: '人工复核' },
  { key: '/interview', icon: <HomeOutlined />, label: '面试工作台' },
  { key: '/admin', icon: <UserOutlined />, label: '用户管理' },
  { key: '/audit', icon: <AuditOutlined />, label: '审计与管理' },
];

/** 后台主布局：所有业务页面共用侧边导航、顶部栏和 Agent 入口。 */
export default function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { currentUser } = useAuth();
  const [agentOpen, setAgentOpen] = useState(false);
  const reviewCountQuery = useQuery({
    queryKey: ['review-queue-count'],
    queryFn: async () => {
      const [openQueue, inReviewQueue] = await Promise.all([
        getReviewQueue({ status: 'open', page: 1, page_size: 1 }),
        getReviewQueue({ status: 'in_review', page: 1, page_size: 1 }),
      ]);
      return openQueue.total + inReviewQueue.total;
    },
  });

  const role: UserRole = currentUser?.role ?? 'reviewer';
  const items: MenuItem[] = useMemo(() => {
    const allowed = MENU_KEYS_BY_ROLE[role] ?? MENU_KEYS_BY_ROLE.reviewer;
    return allItems.filter((item) => item && 'key' in item && allowed.includes(String(item.key)));
  }, [role]);

  // 按当前路径计算高亮菜单；Agent 侧栏不属于业务路由，因此不在这里处理。
  const selected = items?.find(
    (item) =>
      item &&
      'key' in item &&
      location.pathname.startsWith(String(item.key).split('/').slice(0, 2).join('/')),
  )?.key;

  const handleLogout = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <Layout className="app-shell">
      <Sider width={220} theme="light" className="app-sider">
        <div className="brand">
          <div className="brand-mark">RS</div>
          <div>
            <Typography.Text strong>智能招聘助手</Typography.Text>
            <div className="brand-caption">Resume Screening Agent</div>
          </div>
        </div>
        <Menu
          mode="inline"
          selectedKeys={[String(selected ?? '/dashboard')]}
          items={items}
          onClick={({ key }) => {
            navigate(key);
          }}
        />
      </Sider>
      <Layout>
        <Header className="app-header">
          <Typography.Text type="secondary">招聘筛选辅助系统 · 所有结果需人工确认</Typography.Text>
          <Space size="middle">
            {currentUser && (
              <Space size={6}>
                <Typography.Text>{currentUser.username}</Typography.Text>
                <Tag color="blue">{ROLE_LABELS[currentUser.role] ?? currentUser.role}</Tag>
              </Space>
            )}
            <Badge count={reviewCountQuery.data ?? 0} size="small">
              <Button onClick={() => navigate('/review')} title="查看人工复核待办">待办</Button>
            </Badge>
            <Button type="primary" icon={<RobotOutlined />} onClick={() => setAgentOpen(true)}>
              Agent
            </Button>
            <Button icon={<LogoutOutlined />} onClick={handleLogout}>
              退出登录
            </Button>
          </Space>
        </Header>
        <Content className="app-content">
          <Outlet />
        </Content>
      </Layout>
      <AgentDrawer open={agentOpen} onClose={() => setAgentOpen(false)} />
    </Layout>
  );
}
