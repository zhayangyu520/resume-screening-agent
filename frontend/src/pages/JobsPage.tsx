/**
 * 岗位管理页面：真实调用 GET /jobs 与 POST /jobs。
 * 搜索、创建时间排序和分页在前端对后端返回的完整列表处理（后端无对应查询参数）。
 * 新建岗位按钮只对 recruiter/admin 显示，最终权限仍以后端 403 为准。
 */

import { PlusOutlined } from '@ant-design/icons';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Button,
  Card,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Typography,
  message,
} from 'antd';
import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiClient } from '../api/client';
import { apiErrorMessage, isForbidden } from '../api/types';
import type { JobCreateRequest, JobSummary } from '../api/types';
import { useAuth } from '../api/session';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';

const { TextArea } = Input;

/** 允许看到新建按钮的角色；后端仍会做最终权限校验。 */
const WRITE_ROLES = ['recruiter', 'admin'];

export default function JobsPage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { currentUser } = useAuth();
  const [keyword, setKeyword] = useState('');
  const [sortOrder, setSortOrder] = useState<'descend' | 'ascend'>('descend');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [createOpen, setCreateOpen] = useState(false);
  const [form] = Form.useForm<JobCreateRequest>();

  const canCreate = Boolean(currentUser && WRITE_ROLES.includes(currentUser.role));

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['jobs'],
    queryFn: async () => (await apiClient.get<JobSummary[]>('/jobs')).data,
  });

  const createMutation = useMutation({
    mutationFn: async (payload: JobCreateRequest) => {
      await apiClient.post('/jobs', payload);
    },
    onSuccess: async () => {
      message.success('岗位创建成功');
      setCreateOpen(false);
      form.resetFields();
      await queryClient.invalidateQueries({ queryKey: ['jobs'] });
    },
    onError: (error: unknown) => {
      message.error(
        isForbidden(error) ? '无权限创建岗位' : apiErrorMessage(error, '岗位创建失败，请稍后重试'),
      );
    },
  });

  const filtered = useMemo(() => {
    const rows = [...(data ?? [])];
    const trimmed = keyword.trim().toLowerCase();
    const matched = trimmed
      ? rows.filter((job) => job.title.toLowerCase().includes(trimmed) || job.job_id.toLowerCase().includes(trimmed))
      : rows;
    return matched.sort((a, b) => {
      const diff = new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
      return sortOrder === 'descend' ? diff : -diff;
    });
  }, [data, keyword, sortOrder]);

  if (isLoading) return <LoadingState tip="正在加载岗位列表…" />;
  if (isError) {
    return (
      <ErrorState
        message="岗位列表加载失败，请确认登录状态后重试。"
        onRetry={() => void refetch()}
      />
    );
  }

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="岗位管理"
        subtitle="管理 JD、硬性条件和岗位版本"
        extra={
          canCreate ? (
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
              新建岗位
            </Button>
          ) : undefined
        }
      />

      <Card>
        <Space style={{ marginBottom: 16 }} wrap>
          <Input.Search
            allowClear
            placeholder="搜索岗位名称或岗位编号"
            style={{ width: 280 }}
            value={keyword}
            onChange={(event) => {
              setKeyword(event.target.value);
              setPage(1);
            }}
          />
          <Select
            value={sortOrder}
            onChange={(value) => setSortOrder(value)}
            style={{ width: 160 }}
            options={[
              { value: 'descend', label: '创建时间：最新在前' },
              { value: 'ascend', label: '创建时间：最早在前' },
            ]}
          />
          <Typography.Text type="secondary">共 {filtered.length} 个岗位</Typography.Text>
        </Space>

        {filtered.length === 0 ? (
          <EmptyState description="暂无岗位数据，可新建岗位后开始筛选。" />
        ) : (
          <Table<JobSummary>
            rowKey="job_id"
            dataSource={filtered}
            pagination={{
              current: page,
              pageSize,
              onChange: (nextPage, nextSize) => {
                setPage(nextPage);
                setPageSize(nextSize);
              },
              showSizeChanger: true,
            }}
            columns={[
              { title: '岗位编号', dataIndex: 'job_id', width: 150 },
              { title: '岗位名称', dataIndex: 'title' },
              { title: '最新版本', dataIndex: 'latest_version', width: 100 },
              { title: '创建人', dataIndex: 'created_by', width: 120 },
              { title: '更新时间', dataIndex: 'updated_at', width: 180 },
              {
                title: '操作',
                key: 'action',
                width: 100,
                render: (_, job) => (
                  <Button type="link" onClick={() => navigate(`/jobs/${job.job_id}`)}>
                    查看 JD
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Modal
        title="新建岗位"
        open={createOpen}
        okText="创建"
        cancelText="取消"
        confirmLoading={createMutation.isPending}
        onCancel={() => {
          setCreateOpen(false);
          form.resetFields();
        }}
        onOk={() => void form.validateFields().then((values) => createMutation.mutate(values))}
      >
        <Form form={form} layout="vertical" initialValues={{ jd_raw: '' }}>
          <Form.Item name="title" label="岗位名称" rules={[{ required: true, message: '请输入岗位名称' }]}>
            <Input placeholder="例如：Java 后端开发工程师" maxLength={200} />
          </Form.Item>
          <Form.Item name="jd_raw" label="JD 原文" rules={[{ required: true, message: '请输入 JD 原文' }]}>
            <TextArea rows={6} placeholder="粘贴岗位描述原文，结构化解析待 WP-04 接入" />
          </Form.Item>
          <Typography.Text type="secondary">
            保存后生成 v1 版本；JD 结构化解析由后端 WP-04 接入，当前 parsed_jd 可能为空。
          </Typography.Text>
        </Form>
      </Modal>
    </Space>
  );
}
