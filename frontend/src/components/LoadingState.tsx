/**
 * 通用加载态：数据请求中展示，统一文案与居中占位，避免各页面各自实现 Spin。
 */

import { Spin } from 'antd';

export default function LoadingState({ tip = '加载中…' }: { tip?: string }) {
  return (
    <div className="state-placeholder">
      <Spin tip={tip} size="large" />
    </div>
  );
}
