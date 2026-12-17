import type {
  HumanDisposition,
  HumanDispositionRequest,
  ResolveUnknownRequest,
  InterviewQuestionCreateRequest,
  FieldCorrectionRequest,
  ReviewActionRequest,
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
export function correctionPayload(
  field_path: string,
  rawValue: string,
  reason: string,
  expected_version_no: number,
): FieldCorrectionRequest {
  const isList = field_path === 'skills' || field_path === 'certificates';
  const values = rawValue
    .split(/[、,，;；\n]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  const new_value = isList ? [...new Set(values)] : rawValue.trim();
  return { field_path, new_value, reason: reason.trim(), expected_version_no };
}

export function noteActionPayload(
  result_id: string,
  note: string,
  reason: string,
): ReviewActionRequest {
  return {
    result_id,
    action_type: 'note',
    old_value: {},
    new_value: { note: note.trim() },
    reason: reason.trim(),
  };
}

export function requestReviewActionPayload(
  result_id: string,
  field_path: string | undefined,
  reason: string,
): ReviewActionRequest {
  return {
    result_id,
    action_type: 'request_review',
    old_value: {},
    new_value: field_path ? { field_path } : {},
    reason: reason.trim(),
  };
}
