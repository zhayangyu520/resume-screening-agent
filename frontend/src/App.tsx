/**
 * 前端路由入口：把工作台、岗位、上传、任务、结果、候选人、复核、面试和审计页面映射到路由。
 */

import { Navigate, Route, Routes } from 'react-router-dom';
import AppLayout from './layout/AppLayout';
import DashboardPage from './pages/DashboardPage';
import JobsPage from './pages/JobsPage';
import UploadPage from './pages/UploadPage';
import TaskPage from './pages/TaskPage';
import ResultsPage from './pages/ResultsPage';
import CandidatePage from './pages/CandidatePage';
import ReviewPage from './pages/ReviewPage';
import InterviewPage from './pages/InterviewPage';
import AuditPage from './pages/AuditPage';

export default function App() {
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/jobs" element={<JobsPage />} />
        <Route path="/uploads" element={<UploadPage />} />
        <Route path="/tasks/:taskId" element={<TaskPage />} />
        <Route path="/results/:taskId" element={<ResultsPage />} />
        <Route path="/candidates/:candidateCode" element={<CandidatePage />} />
        <Route path="/review" element={<ReviewPage />} />
        <Route path="/interview" element={<InterviewPage />} />
        <Route path="/audit" element={<AuditPage />} />
      </Route>
    </Routes>
  );
}
