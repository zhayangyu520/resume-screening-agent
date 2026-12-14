/**
 * 筛选结果页面：读取任务结果 API，展示候选人分数、证据覆盖率和状态。
 */

import { Button, Card, Space, Table, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import type { ResultsResponse } from '../api/types';
import StatusTag from '../components/StatusTag';

/** 结果页只展示后端确定的排名和状态，不在前端重算分数或改变默认排序。 */
export default function ResultsPage() {
  const { taskId = 'TASK-20261214-001' } = useParams();
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({
    queryKey: ['results', taskId],
    queryFn: async () => (await apiClient.get<ResultsResponse>(`/screening-tasks/${taskId}/results`)).data,
  });

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }}>
        <div>
          <Typography.Title level={2}>筛选结果</Typography.Title>
          <Typography.Text type="secondary">主排序、待人工确认和不匹配列表由后端确定性计算。</Typography.Text>
        </div>
        <Button>导出 CSV</Button>
      </Space>
      <Card>
        <Table
          rowKey="result_id"
          loading={isLoading}
          dataSource={data?.items}
          columns={[
            { title: '候选人编号', dataIndex: 'candidate_code' },
            { title: '总分', render: (_, row) => row.scores?.total_score?.toFixed(1) ?? '-' },
            { title: '技能分', render: (_, row) => row.scores?.skill_score ?? '-' },
            { title: '经验分', render: (_, row) => row.scores?.experience_score ?? '-' },
            { title: '项目分', render: (_, row) => row.scores?.project_score ?? '-' },
            { title: '证据覆盖率', dataIndex: 'evidence_coverage', render: (value: number) => `${Math.round(value * 100)}%` },
            { title: '系统状态', dataIndex: 'eligibility', render: (value) => <StatusTag status={value} /> },
            { title: '人工处置', dataIndex: 'human_disposition', render: (value) => <StatusTag status={value} /> },
            { title: '操作', render: (_, row) => <Button type="link" onClick={() => navigate(`/candidates/${row.candidate_code}`)}>查看详情</Button> },
          ]}
        />
      </Card>
    </Space>
  );
}
