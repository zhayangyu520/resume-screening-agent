/**
 * 上传页面骨架：提供 PDF、DOCX、Markdown 拖拽上传，并对接文件上传 API。
 */

import { InboxOutlined } from '@ant-design/icons';
import { Alert, Card, Space, Typography, Upload } from 'antd';

const { Dragger } = Upload;

export default function UploadPage() {
  return (
    <Space direction="vertical" size={20} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={2}>上传与任务</Typography.Title>
        <Typography.Text type="secondary">批量上传虚构简历并发起筛选。</Typography.Text>
      </div>
      <Alert type="info" showIcon message="当前为契约骨架：上传接口已具备文件校验与哈希计算，MinIO 持久化将在 TL-04 接入。" />
      <Card>
        <Dragger name="file" action="/api/v1/files/upload" multiple accept=".pdf,.docx,.md">
          <p className="ant-upload-drag-icon"><InboxOutlined /></p>
          <p className="ant-upload-text">点击或拖拽 PDF、DOCX、Markdown 简历到这里</p>
          <p className="ant-upload-hint">单文件最大 20 MB，仅使用虚构简历。</p>
        </Dragger>
      </Card>
    </Space>
  );
}
