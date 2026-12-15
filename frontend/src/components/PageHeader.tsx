/**
 * 页面标题组件：统一各页面标题、副标题与右侧操作区，避免每个页面重复布局。
 */

import { Space, Typography } from 'antd';
import type { ReactNode } from 'react';

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  extra?: ReactNode;
}

export default function PageHeader({ title, subtitle, extra }: PageHeaderProps) {
  return (
    <Space style={{ width: '100%', justifyContent: 'space-between' }} align="center">
      <div>
        <Typography.Title level={2} style={{ marginBottom: subtitle ? 4 : 0 }}>
          {title}
        </Typography.Title>
        {subtitle && <Typography.Text type="secondary">{subtitle}</Typography.Text>}
      </div>
      {extra}
    </Space>
  );
}
