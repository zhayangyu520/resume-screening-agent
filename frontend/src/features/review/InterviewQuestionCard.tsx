import { Button, Card, Descriptions, Input, Space, Tag, Typography } from 'antd';
import { useState } from 'react';
import type { ReviewTarget, InterviewQuestion } from '../../api/types';
import { createInterviewQuestions, deleteInterviewQuestion, updateInterviewQuestion } from '../../api/review';
import Action from './ReviewActionModal';
import { drafts, kinds, readQuestions, safeText, invalid } from './reviewValidation';
import { generation } from './reviewPayload';

export default function InterviewQuestionCard({
  q,
  target,
  ids,
  replace,
  conflict,
}: {
  q: InterviewQuestion;
  target: ReviewTarget;
  ids: string[];
  replace: (row?: InterviewQuestion) => void;
  conflict: () => void;
}) {
  const [text, setText] = useState<string>();
  const common = { target, onConflict: conflict };
  const name = '题目 ' + q.question_id;
  const editable = q.draft_status === 'draft';
  async function remove() {
    await deleteInterviewQuestion(q.question_id);
    replace();
  }
  async function update(regenerate: boolean) {
    const data = regenerate
      ? await createInterviewQuestions(generation(target.result_id, q.question_id))
      : await updateInterviewQuestion(q.question_id, { question: text!.trim() });
    const [row] = readQuestions(data, target.result_id, ids, 1);
    if (
      row.draft_status !== 'draft' ||
      (!regenerate && (row.question_id !== q.question_id || row.question !== text!.trim()))
    )
      throw Error(invalid);
    replace(row);
    setText(undefined);
  }
  return (
    <Card
      size="small"
      title={kinds[q.question_type] + ' · ' + q.question_id}
      extra={<Tag color="blue">{drafts[q.draft_status]}</Tag>}
    >
      <Space direction="vertical" size={12} style={{ width: '100%' }}>
        {text === undefined ? (
          <Typography.Text strong>{q.question}</Typography.Text>
        ) : (
          <>
            <Input.TextArea
              aria-label="题目文本"
              rows={3}
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <Typography.Text type={safeText(text) ? 'secondary' : 'danger'}>
              {safeText(text) ? '仅引用下方证据支持的经历，不填写敏感问题。' : '请删除敏感内容并填写有效题目。'}
            </Typography.Text>
          </>
        )}
        <Descriptions
          size="small"
          column={1}
          items={[
            { label: '考察点', children: q.assessment_points.join('、') || '—' },
            { label: 'JD 条件', children: q.jd_requirement_ids.join('、') || '—' },
            { label: '简历证据', children: q.evidence_ids.join('、') },
            { label: '答案参考 / 追问', children: q.answer_guidance || '未提供' },
          ]}
        />
        {editable && (
          <Space wrap>
            {text === undefined ? (
              <>
                <Button onClick={() => setText(q.question)}>编辑</Button>
                <Action
                  {...common}
                  label="重新生成单题"
                  summary={'替换' + name + '的草稿'}
                  execute={() => update(true)}
                />
                <Action
                  {...common}
                  label="删除草稿"
                  summary={'删除' + name + '的服务端草稿'}
                  execute={remove}
                />
              </>
            ) : (
              <>
                <Button onClick={() => setText(undefined)}>取消编辑</Button>
                <Action
                  {...common}
                  label="保存草稿"
                  primary
                  disabled={!safeText(text) || text.trim() === q.question}
                  summary={name + ' 改为 ' + text.trim()}
                  execute={() => update(false)}
                />
              </>
            )}
          </Space>
        )}
      </Space>
    </Card>
  );
}
