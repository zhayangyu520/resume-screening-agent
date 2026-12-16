/**
 * 岗位详情占位页：按 /jobs/:jobId 读取现有 GET /jobs/{job_id}，展示 JD 与版本信息。
 * WP-06 只搭骨架，不实现完整的岗位编辑业务（属于 WP-07）。
 */

import { Card, Descriptions, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { apiClient } from '../api/client';
import ErrorState from '../components/ErrorState';
import LoadingState from '../components/LoadingState';
import PageHeader from '../components/PageHeader';

interface JobDetail {
  job_id: string;
  title: string;
  latest_version: number;
  jd_text?: string;
  created_by?: string;
  updated_at?: string;
}

export default function JobDetailPage() {
  const { jobId } = useParams<{ jobId: string }>();
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['job', jobId],
    queryFn: async () => (await apiClient.get<JobDetail>(`/jobs/${jobId}`)).data,
    enabled: Boolean(jobId),
  });

  if (isLoading) return <LoadingState tip="正在加载岗位详情…" />;
  if (isError) return <ErrorState message="岗位详情加载失败，请稍后重试。" onRetry={() => void refetch()} />;

  return (
    <div>
      <PageHeader title={data?.title ?? '岗位详情'} subtitle={`岗位编号：${jobId ?? '-'}`} />
      <Card style={{ marginTop: 20 }}>
        <Descriptions column={1} bordered size="small">
          <Descriptions.Item label="岗位名称">{data?.title ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="最新版本">{data?.latest_version ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="创建人">{data?.created_by ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="更新时间">{data?.updated_at ?? '-'}</Descriptions.Item>
          <Descriptions.Item label="JD 原文">
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', marginBottom: 0 }}>
              {data?.jd_text ?? '暂无 JD 原文'}
            </Typography.Paragraph>
          </Descriptions.Item>
        </Descriptions>
      </Card>
    </div>
  );
}
