import { Button, Space, Tag } from 'antd';
import { useEffect, useState } from 'react';
import type { AgentConfirmationHistoryItem, PendingConfirmation } from '../../api/types';
import { redact } from './privacy';
import { confirmationAction, deadlineOf } from './context';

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
  const args = card.arguments;
  const supported = card.action === 'start_screening';
  return <section className="confirmation">
    <Tag color={used ? 'green' : 'gold'}>{used ? '已使用' : expired ? '已过期' : '等待确认'}</Tag>
    <strong>{supported ? '发起简历筛选' : '未支持的操作'}</strong>
    <div>{redact(card.summary)}</div>
    <div>影响　{redact(card.impact)}</div>
    <div>{card.reversible ? '可撤销' : '不可撤销'}</div>
    <div className="params">{redact([args.job_code, 'v' + args.job_version_no, args.batch_code, args.weight_profile_id].join(' · '))}</div>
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
