/**
 * 候选人详情页：真实调用 GET /candidates/{candidate_code}?task_code={taskId}。
 * 只展示安全简历字段与原文证据，不展示/请求姓名、手机、邮箱、性别、年龄、籍贯；
 * 分数直接取后端 scores，不重算；面试题/评语/复核接口未实现，显示待接入空状态。
 */

import { useQuery } from '@tanstack/react-query';
import {
  Alert,
  Button,
  Card,
  Collapse,
  Descriptions,
  Empty,
  List,
  Progress,
  Space,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { useState, type ReactNode } from 'react';
import { Link, useSearchParams, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import { downloadCandidateSourceFile } from '../api/files';
import { getScreeningTask } from '../api/tasks';
import { getInterviewQuestions, getReviewComment, getTaskAudit } from '../api/review';
import { apiErrorMessage } from '../api/types';
import type { CandidateDetail, EvidenceRef, InterviewQuestion, ResumeItem, ReviewComment, ScreeningResult } from '../api/types';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';
import StatusTag from '../components/StatusTag';
import { drafts, failure, kinds, readStoredComment, readStoredQuestions } from '../features/review/reviewValidation';

/** 将后端简历条目渲染为可读键值，跳过证据字段（证据在原文证据 Tab 统一展示）。 */
function renderItem(item: ResumeItem, index: number): ReactNode {
  const entries = Object.entries(item).filter(
    ([key, value]) => key !== 'evidence' && value !== null && value !== undefined && value !== '',
  );
  return (
    <Card size="small" key={index} title={`#${index + 1}`}>
      <Descriptions column={1} size="small" bordered>
        {entries.map(([key, value]) => (
          <Descriptions.Item key={key} label={key}>
            {Array.isArray(value) ? value.join('、') : String(value)}
          </Descriptions.Item>
        ))}
      </Descriptions>
    </Card>
  );
}

function renderItemList(items: ResumeItem[], emptyText: string): ReactNode {
  return items.length ? (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      {items.map((item, index) => renderItem(item, index))}
    </Space>
  ) : (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText} />
  );
}

/** 原文证据卡片：展示 quote、字段路径、页码、段落、字符范围、来源类型与来源文件哈希。 */
function EvidenceCard({ evidence }: { evidence: EvidenceRef }) {
  return (
    <Card size="small" type="inner" title={<Typography.Text code>{evidence.field_path}</Typography.Text>}>
      <Space direction="vertical" size={6} style={{ width: '100%' }}>
        <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
          「{evidence.quote}」
        </Typography.Paragraph>
        <Space wrap>
          {evidence.page_no != null && <Tag>第 {evidence.page_no} 页</Tag>}
          {evidence.paragraph_no != null && <Tag>第 {evidence.paragraph_no} 段</Tag>}
          {evidence.char_start != null && evidence.char_end != null && (
            <Tag>字符 {evidence.char_start}–{evidence.char_end}</Tag>
          )}
          <Tag color={evidence.source_type === 'human' ? 'blue' : 'default'}>
            来源：{evidence.source_type ?? 'model'}
          </Tag>
        </Space>
        {evidence.source_file_hash && (
          <Typography.Text type="secondary" style={{ wordBreak: 'break-all' }}>
            来源文件哈希：{evidence.source_file_hash}
          </Typography.Text>
        )}
      </Space>
    </Card>
  );
}

function CandidateInterviewTab({
  resultId,
  ids,
  interviewUrl,
}: {
  resultId: string;
  ids: string[];
  interviewUrl: string;
}) {
  const query = useQuery({
    queryKey: ['candidate-interview', resultId],
    retry: false,
    queryFn: async () =>
      readStoredQuestions(await getInterviewQuestions(resultId), resultId, ids),
  });
  if (query.isLoading) return <LoadingState tip="正在加载面试题草稿…" />;
  if (query.isError) {
    return <ErrorState message={failure(query.error, 'detail')} onRetry={() => void query.refetch()} />;
  }
  if (!query.data?.length) {
    return (
      <Space direction="vertical">
        <EmptyState description="该候选人暂无面试题草稿" />
        <Link to={interviewUrl}>进入面试工作台生成面试题 →</Link>
      </Space>
    );
  }
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert type="info" showIcon message="以下为服务端已保存的面试题草稿，不对外发送。" />
      <List<InterviewQuestion>
        dataSource={query.data}
        renderItem={(item) => (
          <List.Item key={item.question_id}>
            <Card size="small" style={{ width: '100%' }} title={`${kinds[item.question_type]} · ${item.question_id}`} extra={<Tag>{drafts[item.draft_status]}</Tag>}>
              <Space direction="vertical" size={6}>
                <Typography.Text strong>{item.question}</Typography.Text>
                <Typography.Text type="secondary">考察点：{item.assessment_points.join('、') || '—'}</Typography.Text>
                <Typography.Text type="secondary">关联证据：{item.evidence_ids.join('、') || '—'}</Typography.Text>
              </Space>
            </Card>
          </List.Item>
        )}
      />
      <Link to={interviewUrl}>进入面试工作台继续处理 →</Link>
    </Space>
  );
}

function CandidateCommentTab({
  resultId,
  ids,
  interviewUrl,
}: {
  resultId: string;
  ids: string[];
  interviewUrl: string;
}) {
  const query = useQuery({
    queryKey: ['candidate-comment', resultId],
    retry: false,
    queryFn: async () =>
      readStoredComment(await getReviewComment(resultId), resultId, ids),
  });
  if (query.isLoading) return <LoadingState tip="正在加载评语草稿…" />;
  if (query.isError) {
    return <ErrorState message={failure(query.error, 'detail')} onRetry={() => void query.refetch()} />;
  }
  const comment: ReviewComment | undefined = query.data;
  if (!comment) {
    return (
      <Space direction="vertical">
        <EmptyState description="该候选人暂无评语草稿" />
        <Link to={interviewUrl}>进入面试工作台创建评语 →</Link>
      </Space>
    );
  }
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert type="info" showIcon message="评语仅保存为草稿或审核状态，不会自动发送给候选人。" />
      <Card
        size="small"
        title={`评语 ${comment.comment_id}`}
        extra={<Tag>{drafts[comment.status]}</Tag>}
      >
        <Space direction="vertical" size={6}>
          <Typography.Paragraph style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}>
            {comment.draft_text}
          </Typography.Paragraph>
          <Typography.Text type="secondary">关联证据：{comment.evidence_ids.join('、') || '—'}</Typography.Text>
          {comment.reviewer && <Typography.Text type="secondary">审核人：{comment.reviewer}</Typography.Text>}
        </Space>
      </Card>
      <Link to={interviewUrl}>进入面试工作台继续审核 →</Link>
    </Space>
  );
}

function CandidateAuditTab({ taskCode }: { taskCode: string }) {
  const query = useQuery({
    queryKey: ['candidate-task-audit', taskCode],
    retry: false,
    queryFn: async () => getTaskAudit(taskCode, 1),
  });
  if (query.isLoading) return <LoadingState tip="正在加载任务审计历史…" />;
  if (query.isError) {
    return <ErrorState message={failure(query.error, 'audit')} onRetry={() => void query.refetch()} />;
  }
  if (!query.data?.items.length) return <EmptyState description="暂无任务审计记录" />;
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message={`任务 ${taskCode} 的审计事件可能包含其他候选人；此处展示最新 ${query.data.items.length} 条。`}
      />
      <List
        dataSource={query.data.items}
        renderItem={(item) => (
          <List.Item key={item.id}>
            <List.Item.Meta
              title={item.action}
              description={new Date(item.created_at).toLocaleString() + (item.entity_type ? ` · ${item.entity_type}` : '')}
            />
          </List.Item>
        )}
      />
    </Space>
  );
}

export default function CandidatePage() {
  const { candidateCode } = useParams<{ candidateCode: string }>();
  const [searchParams] = useSearchParams();
  const taskCode = searchParams.get('task_code') ?? '';
  const [downloading, setDownloading] = useState(false);

  const query = useQuery({
    queryKey: ['candidate', candidateCode, taskCode],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (taskCode) params.set('task_code', taskCode);
      const suffix = params.toString() ? `?${params.toString()}` : '';
      return (await apiClient.get<CandidateDetail>(`/candidates/${candidateCode}${suffix}`)).data;
    },
    enabled: Boolean(candidateCode),
  });
  const effectiveTaskCode = taskCode || query.data?.result.task_id || '';
  const taskQuery = useQuery({
    queryKey: ['candidate-task', effectiveTaskCode],
    queryFn: () => getScreeningTask(effectiveTaskCode),
    enabled: Boolean(effectiveTaskCode),
    retry: false,
  });

  if (query.isLoading) return <LoadingState tip="正在加载候选人详情…" />;
  if (query.isError || !query.data) {
    return (
      <ErrorState
        message={apiErrorMessage(query.error, '候选人详情加载失败，请确认任务是否已完成或稍后重试。')}
        onRetry={() => void query.refetch()}
      />
    );
  }

  const result: ScreeningResult = query.data.result;
  const resume = query.data.resume;
  const screeningTask = taskQuery.data;
  const jdLabel = screeningTask
    ? `${screeningTask.job_title}（${screeningTask.job_code} · JD v${screeningTask.job_version_no}）`
    : taskQuery.isLoading ? '加载中…' : '-';
  const scores = result.scores;
  const evidence = result.evidence ?? [];
  const evidenceIds = evidence.map((e) => e.evidence_id);
  const interviewUrl = '/interview?' + new URLSearchParams({ task_code: taskCode || result.task_id, candidate_code: result.candidate_code, result_id: result.result_id }).toString();

  const tabItems = [
    {
      key: 'overview',
      label: '总览',
      children: (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          <Descriptions column={2} bordered size="small">
            <Descriptions.Item label="候选人编号">{result.candidate_code}</Descriptions.Item>
            <Descriptions.Item label="筛选结果">{result.result_id}</Descriptions.Item>
            <Descriptions.Item label="系统状态"><StatusTag status={result.eligibility} /></Descriptions.Item>
            <Descriptions.Item label="人工处置"><StatusTag status={result.human_disposition} /></Descriptions.Item>
            <Descriptions.Item label="筛选任务">{result.task_id}</Descriptions.Item>
            <Descriptions.Item label="筛选岗位 / JD版本" span={2}>{jdLabel}</Descriptions.Item>
            <Descriptions.Item label="证据覆盖率">
              {Math.round((result.evidence_coverage ?? 0) * 100)}%
            </Descriptions.Item>
            <Descriptions.Item label="总分">{scores?.total_score?.toFixed(1) ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="简历版本">{resume.resume_version_id}</Descriptions.Item>
            <Descriptions.Item label="意向岗位">{resume.job_intent ?? '-'}</Descriptions.Item>
            <Descriptions.Item label="偏好城市">{resume.preferred_city ?? '-'}</Descriptions.Item>
          </Descriptions>

          <Card size="small" title="匹配亮点 / 排名理由">
            {result.ranking_reasons?.length ? (
              <List
                size="small"
                dataSource={result.ranking_reasons}
                renderItem={(reason) => <List.Item>{reason}</List.Item>}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无排名理由" />
            )}
          </Card>
          <Card size="small" title="画像摘要">
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>
              {result.profile_summary ?? '暂无画像摘要'}
            </Typography.Paragraph>
          </Card>
          <Card size="small" title="技能匹配">
            {result.skill_matches?.length ? (
              <List
                size="small"
                dataSource={result.skill_matches}
                renderItem={(match) => (
                  <List.Item>
                    <Space direction="vertical" size={2}>
                      <Space wrap>
                        <Typography.Text strong>{match.skill}</Typography.Text>
                        <Tag>{match.status}</Tag>
                      </Space>
                      <Typography.Text type="secondary">{match.explanation}</Typography.Text>
                    </Space>
                  </List.Item>
                )}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无技能匹配结论" />
            )}
          </Card>
          <Card size="small" title="硬性条件">
            {result.hard_conditions?.length ? (
              <List
                size="small"
                dataSource={result.hard_conditions}
                renderItem={(condition) => (
                  <List.Item>
                    <Space direction="vertical" size={2}>
                      <Space wrap>
                        <Typography.Text code>{condition.rule_id}</Typography.Text>
                        <Tag>{condition.result}</Tag>
                        <Typography.Text type="secondary">{condition.type}</Typography.Text>
                      </Space>
                      <Typography.Text>{condition.reason}</Typography.Text>
                    </Space>
                  </List.Item>
                )}
              />
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无硬性条件结果" />
            )}
          </Card>
        </Space>
      ),
    },
    {
      key: 'scores',
      label: '分数拆解',
      children: scores ? (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="以下分数与权重直接来自后端结果，页面不重新计算。"
          />
          {([
            ['技能分', scores.skill_score, scores.skill_weight],
            ['经验分', scores.experience_score, scores.experience_weight],
            ['项目分', scores.project_score, scores.project_weight],
          ] as [string, number, number][]).map(([label, score, weight]) => (
            <Card size="small" key={label} title={`${label}（权重 ${weight}）`}>
              <Progress percent={score} />
            </Card>
          ))}
          <Card size="small" title="总分">
            <Progress percent={scores.total_score} status="active" />
          </Card>
        </Space>
      ) : (
        <EmptyState description="当前结果无分数拆解数据" />
      ),
    },
    {
      key: 'background',
      label: '教育与经历',
      children: (
        <Collapse
          items={[
            { key: 'education', label: `教育（${resume.education.length}）`, children: renderItemList(resume.education, '暂无教育经历') },
            { key: 'experience', label: `工作/实习（${resume.experiences.length}）`, children: renderItemList(resume.experiences, '暂无工作经历') },
            { key: 'projects', label: `项目（${resume.projects.length}）`, children: renderItemList(resume.projects, '暂无项目经历') },
            { key: 'certificates', label: `证书（${resume.certificates.length}）`, children: renderItemList(resume.certificates, '暂无证书') },
            {
              key: 'missing',
              label: `缺失字段（${resume.missing_fields?.length ?? 0}）`,
              children: resume.missing_fields?.length ? (
                <List
                  size="small"
                  dataSource={resume.missing_fields}
                  renderItem={(field) => <List.Item>{field}</List.Item>}
                />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="无缺失字段" />
              ),
            },
          ]}
        />
      ),
    },
    {
      key: 'skills',
      label: '技能和项目',
      children: (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Typography.Text strong>技能（{resume.skills.length}）</Typography.Text>
          {renderItemList(resume.skills, '暂无技能')}
          <Typography.Text strong>项目（{resume.projects.length}）</Typography.Text>
          {renderItemList(resume.projects, '暂无项目')}
        </Space>
      ),
    },
    {
      key: 'evidence',
      label: '原文证据',
      children: evidence.length ? (
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Alert
            type="info"
            showIcon
            message="证据来自简历原文引用；可使用页面顶部“下载原始简历”获取对应版本的原始文件。"
          />
          <List
            dataSource={evidence}
            renderItem={(item, index) => (
              <List.Item key={item.evidence_id ?? index}>
                <EvidenceCard evidence={item} />
              </List.Item>
            )}
          />
        </Space>
      ) : (
        <EmptyState description="当前结果暂无原文证据" />
      ),
    },
    {
      key: 'interview',
      label: '面试题',
      children: (
        <CandidateInterviewTab
          resultId={result.result_id}
          ids={evidenceIds}
          interviewUrl={interviewUrl}
        />
      ),
    },
    {
      key: 'comments',
      label: '评语',
      children: (
        <CandidateCommentTab
          resultId={result.result_id}
          ids={evidenceIds}
          interviewUrl={interviewUrl}
        />
      ),
    },
    {
      key: 'audit',
      label: '复核与审计历史',
      children: <CandidateAuditTab taskCode={taskCode || result.task_id} />,
    },
  ];

  async function downloadSourceFile() {
    setDownloading(true);
    try {
      const fileName = await downloadCandidateSourceFile(
        result.candidate_code,
        taskCode || result.task_id,
      );
      message.success(`已开始下载原始文件：${fileName}`);
    } catch (error) {
      message.error(apiErrorMessage(error, '原始文件下载失败，请稍后重试。'));
    } finally {
      setDownloading(false);
    }
  }

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="候选人详情"
        subtitle={`${result.candidate_code} · 任务 ${result.task_id} · ${jdLabel} · 仅展示安全字段与原文证据`}
        extra={
          <Button type="primary" loading={downloading} onClick={() => void downloadSourceFile()}>
            下载原始简历
          </Button>
        }
      />
      <Tabs items={tabItems} />
    </Space>
  );
}
