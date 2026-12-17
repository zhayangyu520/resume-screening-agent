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
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { correctResumeField, getFieldCorrections, getReviewDetail, getTaskAudit, resolveUnknown, setHumanDisposition, submitReviewAction } from '../../api/review';
import type { FieldCorrectionHistoryItem, HumanDisposition, ReviewDetail, ReviewQueueItem } from '../../api/types';
import StatusTag from '../../components/StatusTag';
import LoadingState from '../../components/LoadingState';
import EmptyState from '../../components/EmptyState';
import ErrorState from '../../components/ErrorState';
import Action from './ReviewActionModal';
import { correctionPayload, dispositionPayload, noteActionPayload, requestReviewActionPayload, unknownPayload } from './reviewPayload';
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
  correctionCurrentValue,
  correctionOptions,
  resumeVersionNo,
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

function formatCorrectionValue(value: string | string[] | null | undefined) {
  if (Array.isArray(value)) return value.length ? value.join('、') : '（空）';
  return value && value.trim() ? value : '未提供';
}

function Corrections({ resultId }: { resultId: string }) {
  const q = useQuery({
    queryKey: ['wp09-corrections', resultId],
    retry: false,
    gcTime: 0,
    enabled: validCode(resultId),
    queryFn: async () => getFieldCorrections(resultId),
  });
  if (q.isError) return <Alert type="warning" message="字段补录历史加载失败，请刷新后重试。" />;
  if (q.isLoading) return <Typography.Text type="secondary">正在读取字段补录历史…</Typography.Text>;
  const items: FieldCorrectionHistoryItem[] = q.data ?? [];
  return (
    <Card size="small" title="字段补录历史">
      {items.length ? (
        <List
          size="small"
          dataSource={items}
          renderItem={(item) => (
            <List.Item key={item.correction_id}>
              <List.Item.Meta
                title={`${item.field_path}：${formatCorrectionValue(item.old_value)} → ${formatCorrectionValue(item.new_value)}`}
                description={`版本 v${item.previous_version_no} → v${item.new_version_no} · ${item.actor} · ${new Date(item.created_at).toLocaleString()} · 原因：${item.reason}`}
              />
            </List.Item>
          )}
        />
      ) : (
        <EmptyState description="暂无字段补录记录" />
      )}
    </Card>
  );
}

function ReviewActions({
  target,
  result,
  resume,
  refresh,
}: {
  target: ReviewQueueItem;
  result: ReviewDetail['result'];
  resume: ReviewDetail['resume'];
  refresh: (notice: string) => void;
}) {
  const queryClient = useQueryClient();
  const [rule, pick] = useState<string>();
  const [decision, decide] = useState<'pass' | 'fail' | 'unknown'>();
  const [next, setNext] = useState<HumanDisposition>();
  const [fieldPath, setFieldPath] = useState<string>();
  const [value, setValue] = useState('');

  const pending = result.hard_conditions.filter((h) => h.result === 'unknown');
  const common = { target, onConflict: () => refresh('状态冲突，请核对刷新后的数据。'), sendsReason: true };
  const correctionsQuery = useQuery({
    queryKey: ['wp09-corrections', target.result_id],
    retry: false,
    gcTime: 0,
    enabled: validCode(target.result_id),
    queryFn: async () => getFieldCorrections(target.result_id),
  });
  const expectedVersionNo = resumeVersionNo(resume);
  const latestHistoryVersion = Math.max(
    expectedVersionNo ?? 0,
    ...(correctionsQuery.data ?? []).map((item) => item.new_version_no),
  );
  const staleCurrentTask = expectedVersionNo !== null && latestHistoryVersion > expectedVersionNo;
  const currentCorrectionValue = fieldPath ? correctionCurrentValue(resume, fieldPath) : '';
  const currentDisplay = currentCorrectionValue ? display(currentCorrectionValue) : '未提供';

  async function save(write: Promise<unknown>, successMessage: string) {
    await write;
    await queryClient.invalidateQueries({ queryKey: ['wp09-corrections', target.result_id] });
    refresh(successMessage);
  }

  async function correctField(reason: string) {
    if (!fieldPath || !expectedVersionNo || staleCurrentTask) return;
    const correction = await correctResumeField(
      target.result_id,
      correctionPayload(fieldPath, value, reason, expectedVersionNo),
    );
    await queryClient.invalidateQueries({ queryKey: ['wp09-corrections', target.result_id] });
    refresh(
      `已保存字段补录：${correction.field_path}，简历版本 v${correction.previous_version_no} → v${correction.new_version_no}；当前历史任务保持不变。`,
    );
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
                  save(
                    resolveUnknown(target.result_id, unknownPayload(rule!, decision!, reason)),
                    '已确认规则结论，请以重新查询的处理状态为准。',
                  )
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
              save(
                setHumanDisposition(target.result_id, dispositionPayload(next!, reason)),
                '已更新人工处置，请以重新查询的状态为准。',
              )
            }
          />
        </Space>
      </Card>
      <Card size="small" title="字段修正与补充说明">
        <Space direction="vertical" style={full}>
          <Alert
            type="info"
            message={`当前简历版本：${resume.resume_version_id ?? '未知'}；缺失字段：${resume.missing_fields.length ? display(resume.missing_fields) : '无'}`}
          />
          {staleCurrentTask && (
            <Alert
              type="warning"
              message="该历史任务已有新简历版本，旧任务结果保持不变；如需继续补录，请新建任务。"
            />
          )}
          <Typography.Text type="secondary">
            补录后会创建新的简历版本；当前任务的筛选结果、分数和证据仍绑定旧版本。
          </Typography.Text>
          <Select
            style={full}
            placeholder="选择要补录的字段"
            value={fieldPath}
            disabled={staleCurrentTask}
            onChange={(v) => {
              setFieldPath(v);
              setValue('');
            }}
            options={correctionOptions(resume.missing_fields)}
          />
          {fieldPath && (
            <Typography.Text type="secondary">当前值：{currentDisplay}</Typography.Text>
          )}
          <Input
            disabled={staleCurrentTask}
            status={value && !safeText(value) ? 'error' : undefined}
            placeholder={
              fieldPath === 'skills' || fieldPath === 'certificates'
                ? '多个值用顿号或逗号分隔，不含个人敏感信息'
                : '填写人工核对后的值，不含个人敏感信息'
            }
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
          <Space wrap>
            <Action
              target={target}
              label="确认字段补录"
              sendsReason
              disabled={staleCurrentTask || !fieldPath || !safeText(value) || !expectedVersionNo}
              summary={
                fieldPath
                  ? `${fieldPath} 当前值「${currentDisplay}」→「${display(value)}」；将创建简历版本 v${(expectedVersionNo ?? 0) + 1}，旧任务保持不变`
                  : '请选择补录字段并填写值'
              }
              execute={(reason) => correctField(reason)}
            />
            <Action
              target={target}
              label="添加备注"
              sendsReason
              disabled={staleCurrentTask || !safeText(value)}
              summary="补充当前筛选结果的核验依据"
              execute={(reason) =>
                save(
                  submitReviewAction(noteActionPayload(target.result_id, value, reason)),
                  '已记录补充备注。',
                )
              }
            />
            <Action
              target={target}
              label="请求复审"
              sendsReason
              disabled={staleCurrentTask}
              summary="请求其他审核人员协助核实，不修改条件结论"
              execute={(reason) =>
                save(
                  submitReviewAction(
                    requestReviewActionPayload(target.result_id, fieldPath, reason),
                  ),
                  '已记录复审请求。',
                )
              }
            />
          </Space>
        </Space>
      </Card>
    </Space>
  );
}function Details({ target, refresh }: { target: ReviewQueueItem; refresh: (notice: string) => void }) {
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
          resume={resume}
          refresh={(notice) => {
            refresh(notice);
            void q.refetch();
          }}
        />
      )}
      <Corrections resultId={result_id} />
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
