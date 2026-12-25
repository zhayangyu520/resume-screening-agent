import { Button, Space, Tag } from 'antd';
import { useEffect, useState } from 'react';
import type { AgentConfirmationHistoryItem, PendingConfirmation } from '../../api/types';
import { redact } from './privacy';
import { confirmationAction, confirmationParams, deadlineOf } from './context';

const ACTION_TITLES: Record<string, string> = {
  start_screening: '发起简历筛选',
  resolve_unknown: '确认未知硬性条件',
  generate_interview_questions: '生成面试题草稿',
  generate_comment_draft: '生成评语草稿',
};

interface Props {
  card: PendingConfirmation;
  status?: AgentConfirmationHistoryItem['status'];
  disabled: boolean;
  onConfirm: (action: 'renew' | 'execute') => void;
  onCancel: () => void;
}

export function ConfirmationCard({ card, status, disabled, onConfirm, onCancel }: Props) {
  const deadline = deadlineOf(card.expires_at);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!(deadline > Date.now())) return;
    const timer = window.setTimeout(() => setNow(Date.now()), deadline - Date.now() + 10);
    return () => window.clearTimeout(timer);
  }, [deadline]);
  const used = status === 'used';
  const expired = status === 'expired' || !(deadline > now);
  const action = confirmationAction(card, status, now);
  const renew = action === 'renew';
  const supported = Object.prototype.hasOwnProperty.call(ACTION_TITLES, card.action);
  const title = supported ? ACTION_TITLES[card.action] : '未支持的操作';
  return <section className="confirmation">
    <Tag color={used ? 'green' : 'gold'}>{used ? '已使用' : expired ? '已过期' : '等待确认'}</Tag>
    <strong>{title}</strong>
    <div>{redact(card.summary)}</div>
    <div>影响　{redact(card.impact)}</div>
    <div>{card.reversible ? '可撤销' : '不可撤销'}</div>
    <div className="params">{redact(confirmationParams(card).join(' · '))}</div>
    {(card.plan_id || card.step_id) && <div>
      {card.plan_id && <span>计划 {redact(card.plan_id)}　</span>}
      {card.step_id && <span>步骤 {redact(card.step_id)}</span>}
    </div>}
    <div>有效期至 {Number.isFinite(deadline) ? new Date(deadline).toLocaleString() : '未知'}</div>
    {!used && supported && <Space>
      <Button disabled={disabled} onClick={onCancel}>取消</Button>
      <Button type="primary" disabled={disabled || !action}
        onClick={() => {
          if (!renew && Date.now() >= deadline) setNow(Date.now());
          else if (action) onConfirm(action);
        }}>{renew ? '重新确认' : '确认执行'}</Button>
    </Space>}
  </section>;
}
