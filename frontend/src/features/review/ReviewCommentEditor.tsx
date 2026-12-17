import { Alert, Button, Card, Input, Select, Space, Tag, Typography } from 'antd';
import { useEffect, useState } from 'react';
import type { ReviewComment, ReviewTarget } from '../../api/types';
import { useAuth } from '../../api/session';
import { createReviewComment, updateReviewComment } from '../../api/review';
import { drafts, readComment, safeText, invalid } from './reviewValidation';
import { commentPayload } from './reviewPayload';
import Action from './ReviewActionModal';

export default function ReviewCommentEditor({
  target,
  ids,
  conflict,
  initialComment,
}: {
  target: ReviewTarget;
  ids: string[];
  conflict: () => void;
  initialComment?: ReviewComment | null;
}) {
  const { currentUser } = useAuth();
  const canReview = currentUser?.role === 'reviewer' || currentUser?.role === 'admin';
  const [comment, setComment] = useState<ReviewComment | undefined>(initialComment ?? undefined);
  const [text, setText] = useState('');
  const [editing, setEditing] = useState(false);
  const [selected, select] = useState<string[]>([]);

  useEffect(() => {
    setComment(initialComment ?? undefined);
    setEditing(false);
    setText('');
    select([]);
  }, [initialComment]);
  const common = { target, onConflict: conflict };
  async function create() {
    const data = await createReviewComment(commentPayload(target.result_id, text, selected));
    const row = readComment(data, target.result_id, ids, 'draft');
    if (
      row.draft_text !== text.trim() ||
      row.evidence_ids.length !== selected.length ||
      selected.some((id) => !row.evidence_ids.includes(id))
    )
      throw Error(invalid);
    setComment(row);
    setText('');
    select([]);
  }
  function startRevision() {
    if (!comment || comment.status !== 'returned') return;
    setText(comment.draft_text);
    select([...comment.evidence_ids]);
    setEditing(true);
  }
  async function resubmitRevision() {
    if (!comment || comment.status !== 'returned') throw Error(invalid);
    const evidenceIds = [...new Set(selected)];
    const data = await updateReviewComment(comment.comment_id, {
      draft_text: text.trim(),
      evidence_ids: evidenceIds,
      status: 'draft',
    });
    const row = readComment(data, target.result_id, ids, 'draft', comment.comment_id);
    if (
      row.draft_text !== text.trim() ||
      row.evidence_ids.length !== evidenceIds.length ||
      evidenceIds.some((id) => !row.evidence_ids.includes(id))
    )
      throw Error(invalid);
    setComment(row);
    setEditing(false);
    setText('');
    select([]);
  }
  async function review(status: 'approved' | 'returned') {
    if (!comment || comment.status !== 'draft') throw Error(invalid);
    const data = await updateReviewComment(comment.comment_id, { status });
    const row = readComment(data, target.result_id, ids, status, comment.comment_id);
    if (
      row.draft_text !== comment.draft_text ||
      row.evidence_ids.length !== comment.evidence_ids.length ||
      comment.evidence_ids.some((id) => !row.evidence_ids.includes(id))
    )
      throw Error(invalid);
    setComment(row);
  }
  return (
    <Card title="评语草稿" extra={comment && <Tag>{drafts[comment.status]}</Tag>}>
      <Space direction="vertical" style={{ width: '100%' }} size={12}>
        {comment ? (
          editing ? (
            <>
              <Alert type="warning" message="评语已退回，请修订正文或关联证据后重新提交审核。" />
              <Select
                mode="multiple"
                style={{ width: '100%' }}
                value={selected}
                onChange={select}
                placeholder="选择关联证据"
                options={ids.map((value) => ({ value, label: value }))}
              />
              <Input.TextArea
                aria-label="评语正文"
                rows={4}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              {text && !safeText(text) && <Typography.Text type="danger">请检查空白或敏感内容</Typography.Text>}
              <Space>
                <Button onClick={() => {
                  setEditing(false);
                  setText('');
                  select([]);
                }}>取消修订</Button>
                <Action
                  {...common}
                  label="重新提交审核"
                  primary
                  disabled={!safeText(text) || !selected.length}
                  summary={'修订并重新提交评语 ' + comment.comment_id + '：' + text.trim()}
                  execute={resubmitRevision}
                />
              </Space>
            </>
          ) : (
            <>
              <Typography.Paragraph>{comment.draft_text}</Typography.Paragraph>
              <div>关联证据 · {comment.evidence_ids.join('、')}</div>
              {comment.status === 'draft' && (canReview ? (
                <>
                  <Alert type="info" message="通过或退回只更新审核状态，不会对外发送。" />
                  <Space>
                    <Action
                      {...common}
                      label="审核通过"
                      primary
                      summary={'通过评语 ' + comment.comment_id + '，不对外发送'}
                      execute={() => review('approved')}
                    />
                    <Action
                      {...common}
                      label="退回"
                      summary={'退回评语 ' + comment.comment_id + '，不改变候选人处置'}
                      execute={() => review('returned')}
                    />
                  </Space>
                </>
              ) : (
                <Alert type="info" message="评语草稿由招聘人员创建，审核通过/退回由审核人员或管理员执行。" />
              ))}
              {comment.status === 'returned' && (
                <>
                  <Alert type="warning" message="评语已退回。请修订正文或关联证据后重新提交审核。" />
                  <Button type="primary" onClick={startRevision}>修订并重新提交</Button>
                </>
              )}
            </>
          )
        ) : (
          <>
            <Typography.Text type="secondary">
              请根据已核实的简历证据撰写评语。接口仅支持提交草稿，不会自动撰写或发送。
            </Typography.Text>
            <Select
              mode="multiple"
              style={{ width: '100%' }}
              value={selected}
              onChange={select}
              placeholder="选择关联证据"
              options={ids.map((value) => ({ value, label: value }))}
            />
            <Input.TextArea
              aria-label="评语正文"
              placeholder="填写有证据支持的评语，不含个人敏感信息"
              rows={4}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            {text && !safeText(text) && <Typography.Text type="danger">请检查空白或敏感内容</Typography.Text>}
            <Action
              {...common}
              label="创建评语草稿"
              primary
              disabled={!safeText(text) || !selected.length}
              summary={'依据 ' + selected.join('、') + ' 创建评语草稿：' + text.trim()}
              execute={create}
            />
          </>
        )}
      </Space>
    </Card>
  );
}
