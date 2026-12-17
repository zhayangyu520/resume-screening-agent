/**
 * 岗位详情/JD 编辑页：真实读取 GET /jobs/{job_id} 与版本列表，
 * 支持新增 JD 版本（生成新版本，历史任务仍引用旧版本），并展示后端已解析的结构化 JD。
 * parsed_jd 为空时明确提示"JD 尚未解析，待 WP-04 接入"，不伪造结构化规则。
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Form,
  Input,
  List,
  Modal,
  Space,
  Tag,
  Typography,
  message,
} from 'antd';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { useAuth } from '../api/session';
import { apiErrorMessage, isForbidden } from '../api/types';
import type { JobDetail, JobVersion } from '../api/types';
import ConfirmationDialog from '../components/ConfirmationDialog';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';

const { TextArea } = Input;
const WRITE_ROLES = ['recruiter', 'admin'];

export default function JobDetailPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { currentUser } = useAuth();
  const [newVersionOpen, setNewVersionOpen] = useState(false);
  const [pendingVersion, setPendingVersion] = useState<JobVersion | null>(null);
  const [form] = Form.useForm<{ jd_raw: string }>();
  const canWrite = Boolean(currentUser && WRITE_ROLES.includes(currentUser.role));

  const detailQuery = useQuery({
    queryKey: ['job', jobId],
    queryFn: async () => (await apiClient.get<JobDetail>(`/jobs/${jobId}`)).data,
    enabled: Boolean(jobId),
  });
  const versionsQuery = useQuery({
    queryKey: ['job', jobId, 'versions'],
    queryFn: async () => (await apiClient.get<JobVersion[]>(`/jobs/${jobId}/versions`)).data,
    enabled: Boolean(jobId),
  });

  const createVersion = useMutation({
    mutationFn: async (jdRaw: string) => {
      await apiClient.post(`/jobs/${jobId}/versions`, { jd_raw: jdRaw });
    },
    onSuccess: async () => {
      message.success('新版本已创建；历史任务仍使用旧版本');
      setNewVersionOpen(false);
      form.resetFields();
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['job', jobId] }),
        queryClient.invalidateQueries({ queryKey: ['job', jobId, 'versions'] }),
      ]);
    },
    onError: (error: unknown) => {
      message.error(
        isForbidden(error) ? '无权限创建版本' : apiErrorMessage(error, '版本创建失败，请稍后重试'),
      );
    },
  });

  if (detailQuery.isLoading || versionsQuery.isLoading) {
    return <LoadingState tip="正在加载岗位详情…" />;
  }
  if (detailQuery.isError || versionsQuery.isError) {
    return (
      <ErrorState
        message="岗位详情或版本列表加载失败，请确认岗位是否存在或稍后重试。"
        onRetry={() => {
          void detailQuery.refetch();
          void versionsQuery.refetch();
        }}
      />
    );
  }

  const detail = detailQuery.data;
  const versions = versionsQuery.data ?? [];
  const parsed = detail?.parsed_jd;

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title={detail?.title ?? '岗位详情'}
        subtitle={`岗位编号：${jobId ?? '-'} · 最新版本 v${detail?.latest_version ?? '-'}`}
        extra={
          canWrite ? (
            <Button type="primary" onClick={() => setNewVersionOpen(true)}>
              新增 JD 版本
            </Button>
          ) : undefined
        }
      />

      <Card>
        <Descriptions column={2} bordered size="small">
          <Descriptions.Item label="岗位编号">{detail?.job_id ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="最新版本">v{detail?.latest_version ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="创建人">{detail?.created_by ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="更新时间">{detail?.updated_at ?? '-'}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card title="结构化 JD">
        {parsed ? (
          <Space direction="vertical" size={16} style={{ width: '100%' }}>
            <Alert
              type="success"
              showIcon
              message={`解析状态：${parsed.parse_status ?? 'success'}`}
              description={`解析版本 v${parsed.version_no}；以下规则均来自后端解析结果。`}
            />
            <Card size="small" title="硬性条件">
              {parsed.hard_conditions?.length ? (
                <List
                  size="small"
                  dataSource={parsed.hard_conditions}
                  renderItem={(rule) => (
                    <List.Item>
                      <Space wrap>
                        <Tag>{rule.rule_id}</Tag>
                        <Typography.Text>{rule.type}</Typography.Text>
                        <Typography.Text type="secondary">
                          {rule.operator} {Array.isArray(rule.value) ? rule.value.join('、') : String(rule.value ?? '-')}
                        </Typography.Text>
                      </Space>
                    </List.Item>
                  )}
                />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无硬性条件" />
              )}
            </Card>
            <Card size="small" title="技能组">
              {parsed.skill_groups?.length ? (
                <List
                  size="small"
                  dataSource={parsed.skill_groups}
                  renderItem={(group) => (
                    <List.Item>
                      <Space direction="vertical" size={2}>
                        <Typography.Text strong>
                          {group.group_id}
                          {group.group_id.startsWith('PREF-') ? '（加分技能）' : ''}
                        </Typography.Text>
                        <Typography.Text type="secondary">
                          {group.operator === 'any_of' ? '任一(any_of)' : '必备(all_of)'}：{group.skills?.join('、') || '无'}
                        </Typography.Text>
                        <Typography.Text type="secondary">权重：{group.weight}</Typography.Text>
                      </Space>
                    </List.Item>
                  )}
                />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无技能组" />
              )}
            </Card>
            <Card size="small" title="软性要求">
              {parsed.soft_requirements?.length ? (
                <List
                  size="small"
                  dataSource={parsed.soft_requirements}
                  renderItem={(item) => <List.Item>{item}</List.Item>}
                />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无软性要求" />
              )}
            </Card>
          </Space>
        ) : (
          <Alert
            type="info"
            showIcon
            message="JD 尚未解析，待 WP-04 接入"
            description="当前只展示岗位基础信息；结构化硬性条件、技能组与软性要求将在 JD 解析服务接入后展示。"
          />
        )}
      </Card>

      <Card title={`JD 版本历史（${versions.length}）`}>
        {versions.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无版本记录" />
        ) : (
          <List
            dataSource={versions}
            renderItem={(version) => (
              <List.Item
                actions={[
                  <Button
                    key="use"
                    type="link"
                    onClick={() => setPendingVersion(version)}
                  >
                    使用此版本开始筛选
                  </Button>,
                ]}
              >
                <List.Item.Meta
                  title={
                    <Space wrap>
                      <Typography.Text strong>v{version.version_no}</Typography.Text>
                      {version.is_active && <Tag color="green">当前生效</Tag>}
                      <Tag>{version.rule_version}</Tag>
                    </Space>
                  }
                  description={
                    <Space direction="vertical" size={0}>
                      <Typography.Text type="secondary">创建人：{version.created_by}</Typography.Text>
                      <Typography.Text type="secondary">创建时间：{version.created_at}</Typography.Text>
                      <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>
                        {version.jd_raw}
                      </Typography.Paragraph>
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        )}
      </Card>

      <Modal
        title="新增 JD 版本"
        open={newVersionOpen}
        okText="保存新版本"
        cancelText="取消"
        confirmLoading={createVersion.isPending}
        onCancel={() => {
          setNewVersionOpen(false);
          form.resetFields();
        }}
        onOk={() => void form.validateFields().then((values) => createVersion.mutate(values.jd_raw))}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="jd_raw" label="新的 JD 原文" rules={[{ required: true, message: '请输入 JD 原文' }]}>
            <TextArea rows={8} placeholder="粘贴新的岗位描述原文" />
          </Form.Item>
          <Alert
            type="warning"
            showIcon
            message="保存后将生成新版本；历史任务仍使用旧版本。"
          />
        </Form>
      </Modal>

      <ConfirmationDialog
        open={pendingVersion !== null}
        title="使用该版本开始筛选"
        content={`将使用 ${detail?.title ?? '该岗位'} 的 v${pendingVersion?.version_no ?? '-'} 版本进入上传页。历史任务仍使用旧版本，不受影响。`}
        confirmText="前往上传"
        onCancel={() => setPendingVersion(null)}
        onConfirm={() => {
          const version = pendingVersion;
          setPendingVersion(null);
          if (version) {
            navigate('/uploads', {
              state: { jobCode: version.job_code, jobVersionNo: version.version_no },
            });
          }
        }}
      />
    </Space>
  );
}
