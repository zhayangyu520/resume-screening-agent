import { Button, Input, Select, Space } from 'antd';
import { useState } from 'react';
import type { QueueQuery, AnomalyType } from '../../api/types';
import { anomalies, priorities, states, options, validCode } from './reviewValidation';

export type Filters = Omit<QueueQuery, 'page' | 'page_size'> & { anomaly?: AnomalyType };
export default function ReviewQueueToolbar({ onSearch }: { onSearch: (value: Filters) => void }) {
  const [form, set] = useState<Filters>({});
  const task_code = form.task_code?.trim() || undefined;
  const bad = !!task_code && !validCode(task_code);
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!bad) onSearch({ ...form, task_code });
      }}
    >
      <Space wrap>
        <Input
          allowClear
          aria-label="任务编号"
          placeholder="任务编号"
          status={bad ? 'error' : undefined}
          value={form.task_code ?? ''}
          onChange={(e) => set({ ...form, task_code: e.target.value })}
        />
        <Select
          allowClear
          aria-label="异常类型"
          placeholder="异常类型（本页）"
          style={{ width: 182 }}
          value={form.anomaly}
          options={options(anomalies)}
          onChange={(anomaly) => set({ ...form, anomaly })}
        />
        <Select
          allowClear
          aria-label="优先级"
          placeholder="优先级"
          style={{ width: 110 }}
          value={form.priority}
          options={options(priorities)}
          onChange={(priority) => set({ ...form, priority })}
        />
        <Select
          allowClear
          aria-label="复核状态"
          placeholder="复核状态"
          style={{ width: 125 }}
          value={form.status}
          options={options(states)}
          onChange={(status) => set({ ...form, status })}
        />
        <Button type="primary" htmlType="submit" disabled={bad}>
          查询
        </Button>
        <Button
          onClick={() => {
            set({});
            onSearch({});
          }}
        >
          重置
        </Button>
        {bad && <span>请检查任务编号</span>}
      </Space>
    </form>
  );
}
