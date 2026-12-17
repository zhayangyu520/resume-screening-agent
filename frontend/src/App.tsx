/**
 * 前端路由入口：把工作台、岗位、上传、任务、结果、候选人、复核、面试和审计页面映射到路由。
 */

import { useEffect } from 'react';
import { Navigate, Route, Routes, useNavigate } from 'react-router-dom';
import { setUnauthorizedHandler } from './api/client';
import AuthGuard from './components/AuthGuard';
import AppLayout from './layout/AppLayout';
import LoginPage from './pages/LoginPage';
import DashboardPage from './pages/DashboardPage';
import JobsPage from './pages/JobsPage';
import JobDetailPage from './pages/JobDetailPage';
import UploadPage from './pages/UploadPage';
import TaskPage from './pages/TaskPage';
import ResultsIndexPage from './pages/ResultsIndexPage';
import ResultsPage from './pages/ResultsPage';
import CandidatePage from './pages/CandidatePage';
import ReviewPage from './pages/ReviewPage';
import InterviewPage from './pages/InterviewPage';
import AuditPage from './pages/AuditPage';
import AdminPage from './pages/AdminPage';
import { ForbiddenPage, NotFoundPage, ServerErrorPage } from './pages/ErrorPages';

export default function App() {
  const navigate = useNavigate();

  // 让拦截器在 401 时使用 React Router 跳转，避免整页刷新。
  useEffect(() => {
    setUnauthorizedHandler(() => navigate('/login', { replace: true }));
  }, [navigate]);

  return (
    <Routes>
      {/* 登录页在 AppLayout 之外，不显示导航与 Agent 侧栏。 */}
      <Route path="/login" element={<LoginPage />} />
      {/* 业务页面统一由 AuthGuard 保护，未登录跳转 /login。 */}
      <Route element={<AuthGuard />}>
        <Route element={<AppLayout />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/jobs/:jobId" element={<JobDetailPage />} />
          <Route path="/uploads" element={<UploadPage />} />
          <Route path="/tasks/:taskId" element={<TaskPage />} />
          <Route path="/results" element={<ResultsIndexPage />} />
          <Route path="/results/:taskId" element={<ResultsPage />} />
          <Route path="/candidates/:candidateCode" element={<CandidatePage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/interview" element={<InterviewPage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="/admin" element={<AdminPage />} />
          {/* 错误页：显式路径供页面直接跳转，* 作为未知路径兜底。 */}
          <Route path="/403" element={<ForbiddenPage />} />
          <Route path="/500" element={<ServerErrorPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  );
}
