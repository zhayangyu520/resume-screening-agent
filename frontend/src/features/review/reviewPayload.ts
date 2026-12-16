import type {
  HumanDisposition,
  HumanDispositionRequest,
  ResolveUnknownRequest,
  InterviewQuestionCreateRequest,
} from '../../api/types';

export function unknownPayload(
  rule_id: string,
  decision: ResolveUnknownRequest['decision'],
  reason: string,
): ResolveUnknownRequest {
  return { rule_id, decision, reason: reason.trim() };
}
export function dispositionPayload(disposition: HumanDisposition, reason: string): HumanDispositionRequest {
  return { disposition, reason: reason.trim() };
}
export function generation(result_id: string, questionId?: string): InterviewQuestionCreateRequest {
  return questionId === undefined
    ? { result_id, mode: 'generate_all', count: 6 }
    : { result_id, mode: 'regenerate_one', replace_question_id: questionId };
}
export function commentPayload(result_id: string, text: string, evidence_ids: string[]) {
  return { result_id, draft_text: text.trim(), evidence_ids: [...new Set(evidence_ids)] };
}
