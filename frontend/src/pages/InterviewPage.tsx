import { Alert, Button, Card, Collapse, Input, Space, Table, Tabs } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { createInterviewQuestions, getInterviewQuestions, getReviewComment, getReviewDetail, getTaskResults } from '../api/review';
import { getScreeningTask } from '../api/tasks';
import type { InterviewQuestion, ReviewComment, ReviewDetail, ReviewTarget, ScreeningResult } from '../api/types';
import PageHeader from '../components/PageHeader';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import Action from '../features/review/ReviewActionModal';
import InterviewQuestionCard from '../features/review/InterviewQuestionCard';
import ReviewCommentEditor from '../features/review/ReviewCommentEditor';
import { generation } from '../features/review/reviewPayload';
import {
  checkDetail,
  checkPage,
  failure,
  groupQuestions,
  invalid,
  kinds,
  options,
  readQuestions,
  readStoredComment,
  readStoredQuestions,
  safeEvidence,
  validCode,
} from '../features/review/reviewValidation';

function Picker() {
  const [input, setInput] = useState('');
  const [task, setTask] = useState('');
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ['wp09-results', task, page],
    enabled: !!task,
    retry: false,
    gcTime: 0,
    queryFn: async () => {
      const data = await getTaskResults(task, page);
      if (data?.task_id !== task) throw Error(invalid);
      return checkPage(
        data,
        page,
        (r) => r?.task_id === task && validCode(r.candidate_code) && validCode(r.result_id),
      );
    },
  });
  const taskMeta = useQuery({
    queryKey: ['wp09-task-meta', task],
    enabled: !!task,
    retry: false,
    gcTime: 0,
    queryFn: () => getScreeningTask(task),
  });
  const taskJobLabel = taskMeta.data
    ? `${taskMeta.data.job_title}（${taskMeta.data.job_code} · JD v${taskMeta.data.job_version_no}）`
    : '岗位/JD 信息加载中…';
  return (
    <Card title={task ? `选择任务与候选人 · ${taskJobLabel}` : '选择任务与候选人'}>
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <Alert
          type="info"
          message={taskMeta.data
            ? `本任务使用岗位 ${taskJobLabel} 筛选，结果如下。`
            : '请从复核队列进入，或输入任务编号查询对应的筛选结果。'}
        />
        <Space.Compact>
          <Input placeholder="任务编号" value={input} onChange={(e) => setInput(e.target.value)} />
          <Button
            type="primary"
            disabled={!validCode(input.trim())}
            onClick={() => {
              if (task === input.trim() && page === 1) void q.refetch();
              setTask(input.trim());
              setPage(1);
            }}
          >
            查询结果
          </Button>
        </Space.Compact>
        {task &&
          task === input.trim() &&
          (q.isError ? (
            <ErrorState message={failure(q.error, 'tasks')} onRetry={() => void q.refetch()} />
          ) : !q.data ? (
            <LoadingState />
          ) : (
            <Table<ScreeningResult>
              rowKey="result_id"
              dataSource={q.data.items}
              pagination={{
                current: page,
                total: q.data.total,
                pageSize: q.data.page_size,
                showSizeChanger: false,
                onChange: setPage,
              }}
              columns={[
                { title: '候选人', dataIndex: 'candidate_code' },
                { title: '筛选结果', dataIndex: 'result_id' },
                { title: '筛选岗位 / JD版本', render: () => taskJobLabel },
                {
                  title: '操作',
                  render: (_, r) => (
                    <Link
                      to={
                        '/interview?' +
                        new URLSearchParams({
                          task_code: task,
                          candidate_code: r.candidate_code,
                          result_id: r.result_id,
                        })
                      }
                    >
                      选择
                    </Link>
                  ),
                },
              ]}
            />
          ))}
      </Space>
    </Card>
  );
}

function Drafts({ target, result, initialRows, initialComment }: { target: ReviewTarget; result: ReviewDetail['result']; initialRows: InterviewQuestion[]; initialComment?: ReviewComment }) {
  const [rows, setRows] = useState<InterviewQuestion[]>(initialRows);
  const [blocked, block] = useState(false);
  const [generated, setGenerated] = useState(initialRows.length > 0);
  const ids = result.evidence.filter(safeEvidence).map((e) => e.evidence_id);
  const conflict = () => block(true);
  async function generate() {
    const response = await createInterviewQuestions(generation(target.result_id));
    const batch = readQuestions(response, target.result_id, ids, 6);
    if (batch.some((q) => q.draft_status !== 'draft')) throw Error(invalid);
    setRows(batch);
    setGenerated(true);
  }
  if (blocked)
    return (
      <Alert
        type="warning"
        message="状态冲突，请核对服务端最新草稿后重新选择对象。"
      />
    );
  if (!ids.length) return <EmptyState description="暂无可核验的证据编号，无法关联面试题或评语。" />;
  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Alert
        type="info"
        showIcon
        message="展示当前结果已保存的草稿；刷新或切换账号后会从服务端重新读取，内容不会对外发送。"
      />
      <Collapse
        items={[
          {
            key: 'proof',
            label: '核对简历证据（' + ids.length + '）',
            children: result.evidence.map((e) => (
              <p key={e.evidence_id}>
                {e.evidence_id}　{safeEvidence(e) ? e.quote : '摘录不可展示'}
              </p>
            )),
          },
        ]}
      />
      <Card
        title={'面试题 · ' + rows.length + ' 道'}
        extra={
          <Action
            target={target}
            primary
            label="生成 6 道题"
            disabled={generated}
            summary="为此结果生成六道面试题草稿，请先核实服务端是否已有草稿"
            execute={generate}
            onConflict={conflict}
          />
        }
      >
        <Tabs
          items={options(kinds).map(({ value: key, label }) => {
            const group = groupQuestions(rows, key);
            return {
              key,
              label: label + ' (' + group.length + ')',
              children: group.length ? (
                <Space direction="vertical" size={14} style={{ width: '100%' }}>
                  {group.map((q) => (
                    <InterviewQuestionCard
                      key={q.question_id}
                      q={q}
                      ids={ids}
                      target={target}
                      conflict={conflict}
                      replace={(row) => {
                        if (row && rows.some((x) => x !== q && x.question_id === row.question_id))
                          throw Error(invalid);
                        setRows((old) => old.flatMap((x) => (x !== q ? [x] : row ? [row] : [])));
                      }}
                    />
                  ))}
                </Space>
              ) : (
                <EmptyState description="本次暂无此类题目" />
              ),
            };
          })}
        />
      </Card>
      <ReviewCommentEditor target={target} ids={ids} conflict={conflict} initialComment={initialComment} />
    </Space>
  );
}
function Workspace({ target }: { target: ReviewTarget }) {
  const q = useQuery({
    queryKey: ['wp09-interview', target],
    retry: false,
    gcTime: 0,
    refetchOnReconnect: false,
    queryFn: async () => checkDetail(target, await getReviewDetail(target.task_code, target.candidate_code)),
  });
  const questionsQuery = useQuery({
    queryKey: ['wp09-interview-questions', target.result_id],
    retry: false,
    gcTime: 0,
    queryFn: async () => getInterviewQuestions(target.result_id),
  });
  const commentQuery = useQuery({
    queryKey: ['wp09-review-comment', target.result_id],
    retry: false,
    gcTime: 0,
    queryFn: async () => getReviewComment(target.result_id),
  });
  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Card size="small" extra={<Link to="/interview">重新选择对象</Link>} title="当前对象">
        <Space wrap size={24}>
          <span>任务　{target.task_code}</span>
          <span>候选人　{target.candidate_code}</span>
          <span>结果　{target.result_id}</span>
        </Space>
      </Card>
      {q.isError ? (
        <ErrorState message={failure(q.error, 'detail')} onRetry={() => void q.refetch()} />
      ) : questionsQuery.isError ? (
        <ErrorState message={failure(questionsQuery.error, 'detail')} onRetry={() => void questionsQuery.refetch()} />
      ) : commentQuery.isError ? (
        <ErrorState message={failure(commentQuery.error, 'detail')} onRetry={() => void commentQuery.refetch()} />
      ) : !q.data || q.isFetching || questionsQuery.isLoading || commentQuery.isLoading ? (
        <LoadingState />
      ) : (() => {
        try {
          const ids = q.data.result.evidence.filter(safeEvidence).map((e) => e.evidence_id);
          return (
            <Drafts
              target={target}
              result={q.data.result}
              initialRows={readStoredQuestions(questionsQuery.data, target.result_id, ids)}
              initialComment={readStoredComment(commentQuery.data, target.result_id, ids)}
            />
          );
        } catch (error) {
          return <ErrorState message={failure(error, 'detail')} onRetry={() => void q.refetch()} />;
        }
      })()}
    </Space>
  );
}
export default function InterviewPage() {
  const [params] = useSearchParams();
  const read = (key: string) => (params.getAll(key).length === 1 ? params.get(key)! : '');
  const target = {
    task_code: read('task_code'),
    candidate_code: read('candidate_code'),
    result_id: read('result_id'),
  };
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="面试工作台"
        subtitle="依据岗位要求与简历证据准备面试题，人工审核评语。"
        extra={<Link to="/review">返回人工复核</Link>}
      />
      {Object.values(target).every(validCode) ? (
        <Workspace key={params.toString()} target={target} />
      ) : (
        <Picker />
      )}
    </Space>
  );
}
