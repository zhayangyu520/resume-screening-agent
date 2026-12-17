/**
 * 通用确认弹窗：用于写操作的人工确认，遵循「系统只做辅助建议、写操作需人工确认」原则。
 */

import { Modal, Typography } from 'antd';

interface ConfirmationDialogProps {
  open: boolean;
  title?: string;
  content?: string;
  confirmText?: string;
  cancelText?: string;
  loading?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export default function ConfirmationDialog({
  open,
  title = '请确认操作',
  content = '此操作将由系统执行，请确认是否继续。',
  confirmText = '确认执行',
  cancelText = '取消',
  loading = false,
  onConfirm,
  onCancel,
}: ConfirmationDialogProps) {
  return (
    <Modal
      open={open}
      title={title}
      okText={confirmText}
      cancelText={cancelText}
      onOk={onConfirm}
      onCancel={onCancel}
      okButtonProps={{ loading }}
      cancelButtonProps={{ disabled: loading }}
      closable={!loading}
      maskClosable={!loading}
      keyboard={!loading}
      destroyOnClose
    >
      <Typography.Paragraph>{content}</Typography.Paragraph>
    </Modal>
  );
}
