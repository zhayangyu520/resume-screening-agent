/**
 * 通用空状态：列表或表格无数据时展示，文案可由页面自定义。
 */

import { Empty, Typography } from 'antd';
import type { ReactNode } from 'react';

interface EmptyStateProps {
  description?: ReactNode;
}

export default function EmptyState({ description = '暂无数据' }: EmptyStateProps) {
  return (
    <div className="state-placeholder">
      <Empty
        description={<Typography.Text type="secondary">{description}</Typography.Text>}
      />
    </div>
  );
}
