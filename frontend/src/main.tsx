/**
 * React 应用入口：配置 Ant Design 主题、中文语言包、React Query 和路由容器。
 */

import React from 'react';
import ReactDOM from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import './styles/global.css';

// React Query 负责服务端数据缓存和加载状态，避免页面重复请求。
const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: 1, refetchOnWindowFocus: false },
  },
});

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#1F4E79',
          colorInfo: '#1677FF',
          colorBgLayout: '#F5F7FA',
          borderRadius: 8,
          fontFamily: 'Microsoft YaHei, PingFang SC, sans-serif',
        },
        components: {
          Layout: { headerBg: '#FFFFFF', siderBg: '#FFFFFF' },
          Table: { headerBg: '#F3F6F9' },
        },
      }}
    >
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </QueryClientProvider>
    </ConfigProvider>
  </React.StrictMode>,
);
