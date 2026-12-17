/**
 * 用户管理页面：仅管理员可访问，支持查看用户、新建用户、修改角色和启用/停用账号。
 * 页面不显示密码；所有写操作二次确认并写入后端审计。
 */

import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tag,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useAuth } from '../api/session';
import { apiErrorMessage } from '../api/types';
import type { UserRole, UserSummary } from '../api/types';
import { createUser, listUsers, updateUserRole, updateUserStatus } from '../api/users';
import ConfirmationDialog from '../components/ConfirmationDialog';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';

const ROLE_LABELS: Record<UserRole, string> = {
  recruiter: '招聘人员',
  reviewer: '审核人员',
  admin: '管理员',
};

const ROLE_COLORS: Record<UserRole, string> = {
  recruiter: 'blue',
  reviewer: 'purple',
  admin: 'gold',
};

const ROLE_OPTIONS = (Object.keys(ROLE_LABELS) as UserRole[]).map((value) => ({
  value,
  label: ROLE_LABELS[value],
}));

interface CreateUserValues {
  username: string;
  password: string;
  role: UserRole;
}

interface RoleFormValues {
  role: UserRole;
}

export default function AdminPage() {
  const { currentUser } = useAuth();
  const queryClient = useQueryClient();
  const [createOpen, setCreateOpen] = useState(false);
  const [roleTarget, setRoleTarget] = useState<UserSummary | null>(null);
  const [statusTarget, setStatusTarget] = useState<UserSummary | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [createForm] = Form.useForm<CreateUserValues>();
  const [roleForm] = Form.useForm<RoleFormValues>();

  const query = useQuery({
    queryKey: ['users'],
    enabled: currentUser?.role === 'admin',
    queryFn: listUsers,
  });

  if (!currentUser) return <LoadingState tip="正在确认管理员身份…" />;
  if (currentUser.role !== 'admin') return <Navigate to="/403" replace />;
  if (query.isLoading) return <LoadingState tip="正在加载用户列表…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, '用户列表加载失败，请稍后重试。')}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const refreshUsers = () => queryClient.invalidateQueries({ queryKey: ['users'] });

  function openCreate() {
    createForm.resetFields();
    setCreateOpen(true);
  }

  async function handleCreate(values: CreateUserValues) {
    setSubmitting(true);
    try {
      await createUser(values);
      message.success('用户创建成功');
      setCreateOpen(false);
      createForm.resetFields();
      await refreshUsers();
    } catch (error) {
      message.error(apiErrorMessage(error, '创建用户失败，请稍后重试。'));
    } finally {
      setSubmitting(false);
    }
  }

  function openRole(user: UserSummary) {
    roleForm.setFieldsValue({ role: user.role });
    setRoleTarget(user);
  }

  async function handleRoleUpdate(values: RoleFormValues) {
    if (!roleTarget) return;
    setSubmitting(true);
    try {
      await updateUserRole(roleTarget.id, { role: values.role });
      message.success('用户角色已更新');
      setRoleTarget(null);
      await refreshUsers();
    } catch (error) {
      message.error(apiErrorMessage(error, '修改用户角色失败，请稍后重试。'));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleStatusConfirm() {
    if (!statusTarget) return;
    const nextActive = !statusTarget.is_active;
    setSubmitting(true);
    try {
      await updateUserStatus(statusTarget.id, { is_active: nextActive });
      message.success(nextActive ? '用户已启用' : '用户已停用');
      setStatusTarget(null);
      await refreshUsers();
    } catch (error) {
      message.error(apiErrorMessage(error, nextActive ? '启用用户失败，请稍后重试。' : '停用用户失败，请稍后重试。'));
    } finally {
      setSubmitting(false);
    }
  }

  const columns: ColumnsType<UserSummary> = [
    { title: 'ID', dataIndex: 'id', width: 80 },
    { title: '用户名', dataIndex: 'username', width: 180 },
    {
      title: '角色',
      dataIndex: 'role',
      width: 130,
      render: (role: UserRole) => <Tag color={ROLE_COLORS[role]}>{ROLE_LABELS[role] ?? role}</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'is_active',
      width: 110,
      render: (active: boolean) => <Tag color={active ? 'green' : 'default'}>{active ? '启用' : '停用'}</Tag>,
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      width: 190,
      render: (value: string) => new Date(value).toLocaleString(),
    },
    {
      title: '操作',
      key: 'action',
      render: (_, user) => {
        const isSelf = user.id === currentUser.id;
        return (
          <Space wrap>
            <Button size="small" disabled={isSelf || submitting} onClick={() => openRole(user)}>
              修改角色
            </Button>
            <Button
              size="small"
              danger={user.is_active}
              disabled={isSelf || submitting}
              onClick={() => setStatusTarget(user)}
            >
              {user.is_active ? '停用' : '启用'}
            </Button>
            {isSelf && <Tag color="blue">当前账号</Tag>}
          </Space>
        );
      },
    },
  ];

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="用户管理"
        subtitle="管理登录账号、角色和启用状态，所有写操作写入审计"
        extra={
          <Button type="primary" onClick={openCreate} disabled={submitting}>
            新建用户
          </Button>
        }
      />

      <Alert
        type="info"
        showIcon
        message="仅管理员可访问。用户列表不显示密码；当前登录管理员不能降级或停用自己，系统至少保留一个启用管理员。"
      />

      <Card>
        <Table<UserSummary>
          rowKey="id"
          columns={columns}
          dataSource={query.data}
          pagination={false}
          locale={{ emptyText: '暂无用户' }}
        />
      </Card>

      <Modal
        title="新建用户"
        open={createOpen}
        okText="创建用户"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ loading: submitting }}
        cancelButtonProps={{ disabled: submitting }}
        closable={!submitting}
        maskClosable={!submitting}
        onCancel={() => {
          if (!submitting) setCreateOpen(false);
        }}
        onOk={() => createForm.submit()}
        afterClose={() => createForm.resetFields()}
      >
        <Form<CreateUserValues>
          form={createForm}
          layout="vertical"
          initialValues={{ role: 'recruiter' }}
          onFinish={(values) => void handleCreate(values)}
        >
          <Form.Item
            name="username"
            label="用户名"
            rules={[
              { required: true, message: '请输入用户名' },
              { min: 3, max: 64, message: '用户名长度为 3–64 个字符' },
            ]}
          >
            <Input placeholder="请输入登录用户名" autoComplete="off" />
          </Form.Item>
          <Form.Item
            name="password"
            label="初始密码"
            rules={[
              { required: true, message: '请输入初始密码' },
              { min: 8, max: 128, message: '密码长度为 8–128 个字符' },
            ]}
          >
            <Input.Password placeholder="请输入初始密码" autoComplete="new-password" />
          </Form.Item>
          <Form.Item name="role" label="角色" rules={[{ required: true, message: '请选择角色' }]}>
            <Select options={ROLE_OPTIONS} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="修改用户角色"
        open={roleTarget !== null}
        okText="保存角色"
        cancelText="取消"
        confirmLoading={submitting}
        okButtonProps={{ loading: submitting }}
        cancelButtonProps={{ disabled: submitting }}
        closable={!submitting}
        maskClosable={!submitting}
        onCancel={() => {
          if (!submitting) setRoleTarget(null);
        }}
        onOk={() => roleForm.submit()}
        afterClose={() => roleForm.resetFields()}
      >
        {roleTarget && <Alert type="info" message={`用户：${roleTarget.username}`} />}
        <Form<RoleFormValues> form={roleForm} layout="vertical" onFinish={(values) => void handleRoleUpdate(values)}>
          <Form.Item name="role" label="新角色" rules={[{ required: true, message: '请选择角色' }]}>
            <Select options={ROLE_OPTIONS} />
          </Form.Item>
        </Form>
      </Modal>

      <ConfirmationDialog
        open={statusTarget !== null}
        title={statusTarget?.is_active ? '确认停用用户' : '确认启用用户'}
        content={
          statusTarget
            ? `将${statusTarget.is_active ? '停用' : '启用'}用户 ${statusTarget.username}（${ROLE_LABELS[statusTarget.role]}）。此操作会写入审计。`
            : ''
        }
        confirmText={statusTarget?.is_active ? '确认停用' : '确认启用'}
        loading={submitting}
        onCancel={() => {
          if (!submitting) setStatusTarget(null);
        }}
        onConfirm={() => void handleStatusConfirm()}
      />
    </Space>
  );
}