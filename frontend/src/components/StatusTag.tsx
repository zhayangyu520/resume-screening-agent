/**
 * 状态标签组件：把后端状态枚举映射为中文标签和统一颜色。
 */

import { Tag } from 'antd';

// 状态到中文标签和颜色的唯一映射，避免各页面自行解释状态。
const STATUS_MAP: Record<string, { color: string; label: string }> = {
  eligible: { color: 'green', label: '主排序' },
  review_required: { color: 'orange', label: '待人工确认' },
  rejected: { color: 'red', label: '不匹配' },
  unreviewed: { color: 'default', label: '未处理' },
  shortlisted: { color: 'blue', label: '已入围' },
  on_hold: { color: 'gold', label: '待定' },
  rejected_by_human: { color: 'volcano', label: '人工不匹配' },
  queued: { color: 'default', label: '排队中' },
  running: { color: 'processing', label: '处理中' },
  waiting_review: { color: 'orange', label: '等待复核' },
  completed: { color: 'green', label: '已完成' },
  completed_with_errors: { color: 'gold', label: '部分成功' },
  failed: { color: 'red', label: '失败' },
  cancelled: { color: 'default', label: '已取消' },
};

export default function StatusTag({ status }: { status: string }) {
  const item = STATUS_MAP[status] ?? { color: 'default', label: status };
  return <Tag color={item.color}>{item.label}</Tag>;
}
