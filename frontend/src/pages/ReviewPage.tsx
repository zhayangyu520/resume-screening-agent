import { Alert, Button, Card, Space, Table, Tag } from 'antd';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import PageHeader from '../components/PageHeader';
import LoadingState from '../components/LoadingState';
import EmptyState from '../components/EmptyState';
import ErrorState from '../components/ErrorState';
import { getReviewQueue } from '../api/review';
import type { ReviewQueueItem } from '../api/types';
import ReviewQueueToolbar, { type Filters } from '../features/review/ReviewQueueToolbar';
import ReviewDetailDrawer from '../features/review/ReviewDetailDrawer';
import {
  anomalies,
  priorities,
  states,
  checkPage,
  validRow,
  validCode,
  failure,
} from '../features/review/reviewValidation';

function waiting(value: string) {
  const time = Date.parse(value);
  if (!Number.isFinite(time)) return '未提供';
  const min = Math.floor((Date.now() - time) / 60000);
  return (
    <>
      {new Date(time).toLocaleString()}
      <br />
      {min >= 0 && (
        <small>
          已等待 {Math.floor(min / 60)} 小时 {min % 60} 分
        </small>
      )}
    </>
  );
}
export default function ReviewPage() {
  const [filters, setFilters] = useState<Filters>({});
  const [page, setPage] = useState(1);
  const [selected, select] = useState<ReviewQueueItem>();
  const { anomaly, ...params } = filters;
  const query = useQuery({
    queryKey: ['wp09-queue', params, page],
    gcTime: 0,
    retry: false,
    queryFn: async () => checkPage(await getReviewQueue({ ...params, page, page_size: 20 }), page, validRow),
  });
  const rows = query.data?.items.filter((x) => !anomaly || anomaly === x.anomaly_type);
  function search(next: Filters) {
    select(undefined);
    if (
      page === 1 &&
      next.task_code === filters.task_code &&
      next.status === filters.status &&
      next.priority === filters.priority
    )
      void query.refetch();
    setPage(1);
    setFilters(next);
  }
  const active = query.data?.items.find(
    (r) =>
      r.review_item_id === selected?.review_item_id &&
      r.task_code === selected?.task_code &&
      r.candidate_code === selected?.candidate_code &&
      r.result_id === selected?.result_id,
  );
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <PageHeader
        title="人工复核工作台"
        subtitle="核对异常与证据，分别记录条件结论和人工处置。"
        extra={
          <Button loading={query.isFetching} onClick={() => void query.refetch()}>
            刷新
          </Button>
        }
      />
      <Card>
        <ReviewQueueToolbar onSearch={search} />
      </Card>
      {anomaly && (
        <Alert
          type="info"
          message={
            '异常类型仅筛选当前页，本页匹配 ' +
            (rows?.length ?? 0) +
            ' 条。分页总数为服务端未按异常过滤的结果。'
          }
        />
      )}
      {query.isError ? (
        <ErrorState message={failure(query.error)} onRetry={() => void query.refetch()} />
      ) : !query.data ? (
        <LoadingState />
      ) : (
        <Card title="复核队列">
          <Table<ReviewQueueItem>
            rowKey="review_item_id"
            size="middle"
            loading={query.isFetching}
            dataSource={rows}
            scroll={{ x: 1100 }}
            locale={{
              emptyText: (
                <EmptyState description={anomaly ? '本页没有匹配的异常，可翻页或重置筛选' : '暂无复核待办'} />
              ),
            }}
            pagination={{
              current: page,
              total: query.data.total,
              pageSize: query.data.page_size,
              showSizeChanger: false,
              showTotal: (n) => '共 ' + n + ' 条',
              onChange: (p) => {
                select(undefined);
                setPage(p);
              },
            }}
            columns={[
              { title: '待办编号', dataIndex: 'review_item_id' },
              { title: '岗位', dataIndex: 'job_code' },
              { title: '任务', dataIndex: 'task_code' },
              { title: '候选人', dataIndex: 'candidate_code' },
              { title: '筛选结果', dataIndex: 'result_id' },
              { title: '异常类型', render: (_, r) => anomalies[r.anomaly_type] },
              {
                title: '优先级',
                render: (_, r) => (
                  <Tag color={{ high: 'red', medium: 'orange', low: 'blue' }[r.priority]}>
                    {priorities[r.priority]}
                  </Tag>
                ),
              },
              { title: '开始等待 / 时长', width: 164, dataIndex: 'waiting_since', render: waiting },
              { title: '负责人', render: (_, r) => (validCode(r.owner) ? r.owner : '—') },
              {
                title: '状态',
                render: (_, r) => (
                  <Tag color={{ open: 'gold', in_review: 'processing', resolved: 'green' }[r.status]}>
                    {states[r.status]}
                  </Tag>
                ),
              },
              {
                title: '操作',
                fixed: 'right',
                width: 105,
                render: (_, r) => (
                  <Button type="link" onClick={() => select(r)}>
                    查看原因
                  </Button>
                ),
              },
            ]}
          />
        </Card>
      )}
      {active && !query.isError && (
        <ReviewDetailDrawer
          key={active.review_item_id}
          target={active}
          onClose={() => select(undefined)}
          onRefresh={() => void query.refetch()}
        />
      )}
    </Space>
  );
}
