import {
  Alert,
  Button,
  Card,
  Descriptions,
  Drawer,
  Input,
  List,
  Pagination,
  Radio,
  Select,
  Space,
  Tabs,
  Typography,
} from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { getReviewDetail, getTaskAudit, resolveUnknown, setHumanDisposition } from '../../api/review';
import type { ReviewQueueItem, ReviewDetail, HumanDisposition } from '../../api/types';
import StatusTag from '../../components/StatusTag';
import LoadingState from '../../components/LoadingState';
import EmptyState from '../../components/EmptyState';
import ErrorState from '../../components/ErrorState';
import Action from './ReviewActionModal';
import { dispositionPayload, unknownPayload } from './reviewPayload';
import {
  anomalies,
  checkDetail,
  checkPage,
  dispositions,
  options,
  failure,
  mayResolve,
  safeEvidence,
  safeText,
  validCode,
} from './reviewValidation';

function Audit({ task }: { task: string }) {
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ['wp09-audit', task, page],
    retry: false,
    gcTime: 0,
    queryFn: async () =>
      checkPage(await getTaskAudit(task, page), page, (e) => e?.task_code === task && validCode(e.action)),
  });
  if (q.isError)
    return failure(q.error, 'audit') === '暂无审计记录' ? (
      <EmptyState description="暂无审计记录" />
    ) : (
      <ErrorState message={failure(q.error, 'audit')} onRetry={() => void q.refetch()} />
    );
  if (!q.data) return <LoadingState />;
  return (
    <>
      <Alert message={'任务 ' + task + ' 的全部审计事件，可能包含其他候选人。'} type="info" />
      <List
        dataSource={q.data.items}
        locale={{ emptyText: <EmptyState description="暂无审计记录" /> }}
        renderItem={(e) => (
          <List.Item>
            <List.Item.Meta
              title={e.action}
              description={
                new Date(e.created_at).toLocaleString() +
                ' · 操作人编号 ' +
                (Number.isInteger(e.actor_id) ? e.actor_id : '—')
              }
            />
          </List.Item>
        )}
      />
      <Pagination
        hideOnSinglePage
        current={page}
        total={q.data.total}
        pageSize={q.data.page_size}
        showSizeChanger={false}
        onChange={setPage}
      />
    </>
  );
}
const full = { width: '100%' };
function display(value: unknown, hidden: string[] = []) {
  const text = Array.isArray(value) ? value.join('、') : String(value ?? '');
  return safeText(text) && !hidden.some((quote) => text.includes(quote)) ? text : '未提供可展示内容';
}

function ReviewActions({
  target,
  result,
  refresh,
}: {
  target: ReviewQueueItem;
  result: ReviewDetail['result'];
  refresh: (notice: string) => void;
}) {
  const [rule, pick] = useState<string>();
  const [decision, decide] = useState<'pass' | 'fail' | 'unknown'>();
  const [next, setNext] = useState<HumanDisposition>();
  const [field, setField] = useState<string>();
  const [value, setValue] = useState('');

  const pending = result.hard_conditions.filter((h) => h.result === 'unknown');
  const evidence = result.evidence.find((e) => e.evidence_id === field);
  const missing = '通用复核动作的类型和字段结构尚未约定，暂不能提交。';
  const common = { target, onConflict: () => refresh('状态冲突，请核对刷新后的数据。'), sendsReason: true };
  async function save(write: Promise<unknown>) {
    await write;

    refresh('已收到接口响应，请以重新查询的处理状态为准。');
  }
  return (
    <Space direction="vertical" size={16} style={full}>
      {pending.length > 0 && (
        <Card size="small" title="确认待核验条件">
          <Space direction="vertical" style={full}>
            <Select
              style={full}
              placeholder="选择待核验规则"
              value={rule}
              options={pending.map((h) => ({ value: h.rule_id, label: h.rule_id }))}
              onChange={(id) => {
                pick(id);
                decide(undefined);
              }}
            />
            <Radio.Group
              value={decision}
              onChange={(e) => decide(e.target.value)}
              options={[
                { label: '满足要求', value: 'pass' },
                { label: '不满足', value: 'fail' },
                { label: '无法判断', value: 'unknown' },
              ]}
            />
            {decision === 'unknown' ? (
              <Alert type="info" message="该条件保持未决。证据不足时可补充备注或请求复审。" />
            ) : (
              <Action
                {...common}
                primary
                label="确认复核"
                disabled={!rule || !decision || !mayResolve(result, rule, decision)}
                summary={
                  '规则 ' +
                  rule +
                  ' 从未决改为' +
                  (decision === 'pass' ? '满足' : '不满足') +
                  '，不改变人工处置'
                }
                execute={(reason) =>
                  save(resolveUnknown(target.result_id, unknownPayload(rule!, decision!, reason)))
                }
              />
            )}
          </Space>
        </Card>
      )}
      <Card size="small" title="人工处置" extra={<StatusTag status={result.human_disposition} />}>
        <Space wrap>
          <Select
            placeholder="选择处置状态"
            style={{ width: 190 }}
            options={options(dispositions)}
            value={next}
            onChange={setNext}
          />
          <Action
            {...common}
            primary
            label="设置人工处置"
            disabled={!next || next === result.human_disposition}
            summary={
              dispositions[result.human_disposition] +
              ' → ' +
              (next && dispositions[next]) +
              '，仅改变人工处置'
            }
            execute={(reason) =>
              save(setHumanDisposition(target.result_id, dispositionPayload(next!, reason)))
            }
          />
        </Space>
      </Card>
      <Card size="small" title="字段修正与补充说明">
        <Space direction="vertical" style={full}>
          <Alert type="warning" message={missing} />
          <Select
            style={full}
            placeholder="选择证据对应的字段路径"
            value={field}
            onChange={(v) => {
              setField(v);
              setValue('');
            }}
            options={result.evidence
              .filter(safeEvidence)
              .map((e) => ({ label: e.field_path + ' · ' + e.evidence_id, value: e.evidence_id }))}
          />
          {evidence && safeEvidence(evidence) && <div>证据摘录（不等同于字段原值） · {evidence.quote}</div>}
          <Input
            status={value && !safeText(value) ? 'error' : undefined}
            placeholder="填写修正值，不含个人敏感信息"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <Space wrap>
            <Action
              target={target}
              label="修正字段"
              gap={missing}
              disabled={!evidence || !safeText(value)}
              summary={evidence?.field_path + ' 修改为 ' + display(value)}
            />
            <Action target={target} label="添加备注" gap={missing} summary="补充当前筛选结果的核验依据" />
            <Action
              target={target}
              label="请求复审"
              gap={missing}
              summary="请求其他审核人员协助核实，不修改条件结论"
            />
          </Space>
        </Space>
      </Card>
    </Space>
  );
}
function Details({ target, refresh }: { target: ReviewQueueItem; refresh: (notice: string) => void }) {
  const { task_code, candidate_code, result_id } = target;
  const q = useQuery({
    queryKey: ['wp09-detail', task_code, candidate_code, result_id],
    retry: false,
    gcTime: 0,
    enabled: validCode(result_id),
    queryFn: async () => checkDetail(target, await getReviewDetail(task_code, candidate_code)),
  });
  if (!validCode(result_id)) return <Alert type="warning" message="缺少可信结果编号，暂不可处理。" />;
  if (q.isError) return <ErrorState message={failure(q.error, 'detail')} onRetry={() => void q.refetch()} />;
  if (!q.data || q.isFetching) return <LoadingState />;
  const { result: r, resume } = q.data;
  // 规则说明可能重复引用不可展示的原始摘录。
  const hidden = r.evidence
    .filter((e) => !safeEvidence(e) && typeof e.quote === 'string')
    .map((e) => e.quote.trim())
    .filter(Boolean);
  return (
    <Space direction="vertical" size={16} style={full}>
      <Descriptions
        bordered
        size="small"
        column={2}
        items={[
          { label: '系统筛选', children: <StatusTag status={r.eligibility} /> },
          { label: '人工处置', children: <StatusTag status={r.human_disposition} /> },
          {
            label: '缺失字段',
            span: 2,
            children: resume.missing_fields.length ? display(resume.missing_fields) : '无缺失记录',
          },
        ]}
      />
      <Card size="small" title="规则与证据">
        {(!r.hard_conditions.length || target.anomaly_type !== 'hard_condition_unknown') && (
          <Typography.Text type="secondary">
            队列未提供详细原因。以下为筛选结果中的规则和证据。
          </Typography.Text>
        )}
        {r.hard_conditions.map((h) => (
          <Card
            key={h.rule_id}
            type="inner"
            size="small"
            title={h.rule_id}
            extra={{ pass: '满足', fail: '不满足', unknown: '待核验' }[h.result]}
          >
            <p>{display(h.reason, hidden)}</p>
            <Descriptions
              column={2}
              size="small"
              items={[
                { label: '岗位要求', children: display(h.expected, hidden) },
                { label: '实际记录', children: display(h.actual, hidden) },
              ]}
            />
            <Typography.Text type="secondary">
              关联证据 · {h.evidence_ids.join('、') || '未提供'}
            </Typography.Text>
          </Card>
        ))}
        {r.evidence.map((e) => (
          <p key={e.evidence_id}>
            <b>{e.evidence_id}</b>　{safeEvidence(e) ? e.quote : '摘录不可展示'}
          </p>
        ))}
        {!r.evidence.length && <p>暂无可核验的简历证据</p>}
      </Card>
      {target.status !== 'resolved' && (
        <ReviewActions
          target={target}
          result={r}
          refresh={(notice) => {
            refresh(notice);
            void q.refetch();
          }}
        />
      )}
      <Link to={'/interview?' + new URLSearchParams({ task_code, candidate_code, result_id })}>
        进入面试工作台 →
      </Link>
    </Space>
  );
}
export default function ReviewDetailDrawer({
  target,
  onClose,
  onRefresh,
}: {
  target: ReviewQueueItem;
  onClose: () => void;
  onRefresh: () => void;
}) {
  const [notice, setNotice] = useState('');
  const [version, setVersion] = useState(0);
  const { task_code, candidate_code } = target;
  return (
    <Drawer
      open
      width={660}
      title={candidate_code + ' · ' + task_code}
      onClose={onClose}
      extra={
        <Link
          to={'/candidates/' + encodeURIComponent(candidate_code) + '?' + new URLSearchParams({ task_code })}
        >
          候选人详情
        </Link>
      }
    >
      <Alert
        type="warning"
        showIcon
        message={anomalies[target.anomaly_type]}
        description={[
          target.job_code,
          target.review_item_id,
          validCode(target.result_id) ? target.result_id : '结果未提供',
        ].join(' / ')}
      />
      {notice && <Alert type="info" message={notice} closable onClose={() => setNotice('')} />}
      <Tabs
        destroyOnHidden
        items={[
          {
            key: 'detail',
            label: '核验与处理',
            children: (
              <Details
                target={target}
                refresh={(message) => {
                  setNotice(message);
                  setVersion((v) => v + 1);
                  onRefresh();
                }}
              />
            ),
          },
          { key: 'audit', label: '任务审计历史', children: <Audit key={version} task={task_code} /> },
        ]}
      />
    </Drawer>
  );
}
