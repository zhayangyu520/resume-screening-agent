import { Tag } from 'antd';
import type { AgentMode, AgentPlan, PlanStepStatus } from '../../api/types';
import { MODE_LABEL, STEP_STATUS_COLOR, STEP_STATUS_LABEL } from './plan';
import { redact } from './privacy';

/** 仅当模式存在且不是 single 时显示强调标记；旧响应无 mode 时不显示。 */
export function ModeBadge({ mode }: { mode?: AgentMode }) {
  if (!mode || mode === 'single') return null;
  return <div className="agent-mode" role="status">
    <Tag color={mode === 'react' ? 'purple' : 'blue'}>模式：{MODE_LABEL[mode]}</Tag>
  </div>;
}

/** 展示计划步骤状态时间线；所有可展示文本均已在合并阶段脱敏，这里再兜底一次。 */
export function PlanTimeline({ plan }: { plan: AgentPlan | null }) {
  if (!plan || !plan.steps.length) return null;
  return <section className="plan-timeline" aria-label="计划步骤时间线">
    <strong>执行计划 · {redact(plan.plan_id)} · {MODE_LABEL[plan.mode]}</strong>
    <ol className="plan-steps">
      {plan.steps.map((step, index) => {
        const status: PlanStepStatus = step.status;
        const summary = step.result_summary ? redact(step.result_summary) : '';
        const failed = status === 'failed';
        return <li key={step.step_id + '-' + index} className={'plan-step plan-step-' + status}>
          <div className="plan-step-head">
            <span className="plan-step-id">步骤 {redact(step.step_id)}</span>
            <Tag color={STEP_STATUS_COLOR[status]}>{STEP_STATUS_LABEL[status]}</Tag>
          </div>
          <div>工具：{redact(step.tool_name) || '—'}</div>
          {typeof step.duration_ms === 'number' && <div>耗时：{step.duration_ms} ms</div>}
          <div>重试：{step.retry_count}</div>
          {failed && step.error_code && <div>错误码：{redact(step.error_code)}</div>}
          {summary && <div>摘要：{summary}</div>}
          {step.evidence_ids.length > 0 && <div>证据：{step.evidence_ids.map(id => redact(id)).join('、')}</div>}
        </li>;
      })}
    </ol>
  </section>;
}
