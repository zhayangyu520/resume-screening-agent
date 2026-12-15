/**
 * 上传页面：提供 PDF、DOCX、Markdown 拖拽上传，并通过 apiClient 调用上传 API。
 *
 * 关键变更：使用 customRequest 代替 antd Upload 的 action 属性，
 * 确保请求经过 Axios 拦截器自动附带 Bearer Token；响应展示新增的文件元数据字段。
 * 本页只做上传鉴权适配，不扩展 WP-07 的完整上传业务流程。
 */

import { CheckCircleTwoTone, InboxOutlined } from '@ant-design/icons';
import { Alert, Card, List, Space, Tag, Typography, Upload, message } from 'antd';
import type { UploadProps } from 'antd';
import { useState } from 'react';
import { apiClient } from '../api/client';
import type { FileUploadResponse } from '../api/types';

const { Dragger } = Upload;

/** 已上传文件的展示条目，保留后端返回的元数据。 */
interface UploadEntry {
  uid: string;
  response: FileUploadResponse;
}

export default function UploadPage() {
  const [entries, setEntries] = useState<UploadEntry[]>([]);

  const customRequest: UploadProps['customRequest'] = async (options) => {
    const { file, onSuccess, onError } = options;
    const formData = new FormData();
    formData.append('file', file as File);

    try {
      // 走 apiClient 才会经过拦截器，自动携带 Authorization: Bearer <access_token>。
      const { data } = await apiClient.post<FileUploadResponse>('/files/upload', formData);
      setEntries((prev) => [
        { uid: `${Date.now()}-${(file as File).name}`, response: data },
        ...prev,
      ]);
      message.success(`${data.file_name} 上传成功`);
      onSuccess?.(data);
    } catch (error) {
      // 不输出错误对象内容，避免令牌或请求头被写入控制台。
      message.error('上传失败，请确认登录状态或文件是否符合要求');
      onError?.(error as Error);
    }
  };

  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={2}>上传与任务</Typography.Title>
        <Typography.Text type="secondary">批量上传虚构简历并发起筛选。</Typography.Text>
      </div>

      <Alert
        type="info"
        showIcon
        message="上传接口已启用登录鉴权；当前页面只处理文件上传，批次与筛选任务流程将在 WP-07 完善。"
      />

      <Card>
        <Dragger
          name="file"
          customRequest={customRequest}
          multiple
          accept=".pdf,.docx,.md"
          showUploadList={false}
        >
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text">点击或拖拽 PDF、DOCX、Markdown 简历到这里</p>
          <p className="ant-upload-hint">单文件最大 20 MB，仅使用虚构简历。</p>
        </Dragger>
      </Card>

      {entries.length > 0 && (
        <Card title="上传结果">
          <List
            dataSource={entries}
            renderItem={(entry) => {
              const file = entry.response;
              return (
                <List.Item>
                  <List.Item.Meta
                    avatar={
                      file.duplicate ? (
                        <CheckCircleTwoTone twoToneColor="#52c41a" />
                      ) : (
                        <CheckCircleTwoTone twoToneColor="#1F4E79" />
                      )
                    }
                    title={
                      <Space wrap>
                        <Typography.Text strong>{file.file_name}</Typography.Text>
                        <Tag>{file.status}</Tag>
                        {file.duplicate && <Tag color="orange">重复文件</Tag>}
                      </Space>
                    }
                    description={
                      <Space direction="vertical" size={0}>
                        <Typography.Text type="secondary" copyable={{ text: file.file_id }}>
                          file_id: {file.file_id}
                        </Typography.Text>
                        <Typography.Text type="secondary">
                          batch_code: {file.batch_code}
                        </Typography.Text>
                        <Typography.Text type="secondary">object_key: {file.object_key}</Typography.Text>
                      </Space>
                    }
                  />
                </List.Item>
              );
            }}
          />
        </Card>
      )}
    </Space>
  );
}
