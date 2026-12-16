import { Alert, Button, Input, Modal, Space, Typography } from 'antd';
import { useRef, useState } from 'react';
import ConfirmationDialog from '../../components/ConfirmationDialog';
import type { ReviewTarget } from '../../api/types';
import { failure, safeText, confirmationGate } from './reviewValidation';

type ActionProps = {
  target: ReviewTarget;
  label: string;
  summary: string;
  execute?: (reason: string) => Promise<void>;
  disabled?: boolean;
  primary?: boolean;
  local?: boolean;
  sendsReason?: boolean;
  gap?: string;
  onConflict?: () => void;
};
export default function ReviewActionModal({
  target,
  label,
  summary,
  execute,
  disabled,
  primary,
  local,
  sendsReason,
  gap,
  onConflict,
}: ActionProps) {
  const [step, setStep] = useState<'closed' | 'reason' | 'confirm' | 'writing'>('closed');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const gate = useRef(confirmationGate());
  const object = [target.task_code, target.candidate_code, target.result_id].join(' / ');
  const note = local
    ? '仅从当前页面移除。不会删除服务器记录，也不会写入服务端审计。'
    : '仅影响当前筛选结果。操作应纳入审计，以服务端记录为准。' +
      (sendsReason ? '' : '当前接口不接收原因，原因仅供本次确认。');
  const close = () => {
    gate.current.cancel();
    setStep('closed');
    setReason('');
  };
  async function submit() {
    if (step !== 'confirm' || !execute || disabled || !safeText(reason) || !gate.current.consume()) return;

    setStep('writing');
    try {
      await execute(reason.trim());
      close();
    } catch (e) {
      setError(failure(e));
      setStep('reason');
      if ((e as { response?: { status?: number } })?.response?.status === 409) onConflict?.();
    }
  }
  return (
    <>
      <Button
        type={primary ? 'primary' : 'default'}
        danger={local}
        disabled={disabled}
        loading={step === 'writing'}
        onClick={() => {
          setError('');
          setStep('reason');
        }}
      >
        {label}
      </Button>
      <Modal
        title={label}
        open={step === 'reason' || step === 'writing'}
        onCancel={close}
        cancelButtonProps={{ disabled: step === 'writing' }}
        closable={step !== 'writing'}
        maskClosable={false}
        keyboard={step !== 'writing'}
        okText={gap ? '暂不可提交' : '核对操作'}
        confirmLoading={step === 'writing'}
        okButtonProps={{ disabled: !safeText(reason) || !execute || disabled }}
        onOk={() => {
          gate.current.arm();
          setStep('confirm');
        }}
      >
        <Space direction="vertical" style={{ width: '100%' }}>
          <Typography.Text type="secondary">{object}</Typography.Text>
          <div>{summary}</div>
          {!gap && <Alert type="info" message={note} />}
          {gap && <Alert type="warning" message={gap} />}
          {error && <Alert type="error" message={error} description="如需重试，请重新核对并确认。" />}
          <label>
            操作原因（必填）
            <Input.TextArea
              aria-label="操作原因"
              rows={3}
              maxLength={500}
              showCount
              disabled={step === 'writing'}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="请说明依据，不含个人敏感信息"
            />
          </label>
          {reason && !safeText(reason) && (
            <Typography.Text type="danger">请输入非空且不含敏感信息的原因</Typography.Text>
          )}
        </Space>
      </Modal>
      <ConfirmationDialog
        open={step === 'confirm'}
        title={'确认' + label}
        content={object + '。' + summary + '。原因：' + reason.trim() + '。' + note + '这是不可撤销操作。'}
        onCancel={() => {
          gate.current.cancel();
          setStep('reason');
        }}
        onConfirm={() => void submit()}
      />
    </>
  );
}
