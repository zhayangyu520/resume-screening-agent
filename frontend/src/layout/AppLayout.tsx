/**
 * 后台主布局：提供左侧导航、顶部上下文栏、页面内容区和 Agent 入口。
 */

import {
  AuditOutlined,
  DashboardOutlined,
  FileSearchOutlined,
  FormOutlined,
  HomeOutlined,
  RobotOutlined,
  TeamOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { Badge, Button, Layout, Menu, Space, Typography } from 'antd';
import type { MenuProps } from 'antd';
import { useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import AgentDrawer from './AgentDrawer';

const { Header, Sider, Content } = Layout;

const items: MenuProps['items'] = [
  { key: '/dashboard', icon: <DashboardOutlined />, label: '工作台' },
  { key: '/jobs', icon: <FormOutlined />, label: '岗位管理' },
  { key: '/uploads', icon: <UploadOutlined />, label: '上传与任务' },
  { key: '/results/TASK-20261214-001', icon: <FileSearchOutlined />, label: '筛选结果' },
  { key: '/review', icon: <TeamOutlined />, label: '人工复核' },
  { key: '/interview', icon: <HomeOutlined />, label: '面试工作台' },
  { key: '/audit', icon: <AuditOutlined />, label: '审计与管理' },
];

/** 后台主布局：所有业务页面共用侧边导航、顶部栏和 Agent 入口。 */
export default function AppLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const [agentOpen, setAgentOpen] = useState(false);
  // 根据当前路径计算高亮菜单；Agent 侧栏不属于业务路由，因此不在这里处理。
  const selected = items?.find((item) => item && 'key' in item && location.pathname.startsWith(String(item.key).split('/').slice(0, 2).join('/')))?.key;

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
        <Menu mode="inline" selectedKeys={[String(selected ?? '/dashboard')]} items={items} onClick={({ key }) => navigate(key)} />
      </Sider>
      <Layout>
        <Header className="app-header">
          <Typography.Text type="secondary">招聘筛选辅助系统 · 所有结果需人工确认</Typography.Text>
          <Space>
            <Badge count={2} size="small"><Button>待办</Button></Badge>
            <Button type="primary" icon={<RobotOutlined />} onClick={() => setAgentOpen(true)}>Agent</Button>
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
