export interface Capabilities {
  architecture: {
    frontend: string;
    backend: string;
    database: string;
  };
  runtime: {
    environment: string;
    database_kind: string;
    model_provider: string;
    model_ready: boolean;
    security_ready: boolean;
  };
  content: {
    workbook_configured: boolean;
    workbook_exists: boolean;
    assets_configured: boolean;
    assets_exist: boolean;
  };
}

export interface Health {
  status: string;
  database?: string;
  version?: string;
  reason?: string;
}

export interface PilotPolicy {
  consent_version: string;
  policy_sha256: string;
  document: string;
  learning_notice?: string | null;
}

export interface PilotStatus {
  roles: string[];
  current_consent_granted: boolean;
  latest_consent_decision: string | null;
  deletion_request_status: string | null;
  learning_access_allowed?: boolean | null;
  roster_required?: boolean;
  roster_bound?: boolean;
}

export interface TeacherFinalStudent {
  student_reference: string;
  student_number: string | null;
  full_name: string | null;
  beginner: {
    total_stages: number;
    practice_started_stages: number;
    assessed_stages: number;
    passed_stages: number;
    has_saved_reading_position: boolean;
  } | null;
  summary: {
    completed_topic_ids: string[];
    topic_total: number;
    answered_questions: number;
    checked_questions: number;
    has_topic_records: boolean;
    has_saved_practice: boolean;
    has_older_bank_records: boolean;
    has_unreadable_records: boolean;
    last_activity_at: string | null;
  } | null;
}

export interface TeacherFinalProgress {
  course_id: string;
  cohort_code: string;
  cohorts: string[];
  registered_total: number;
  visible_total: number;
  offset: number;
  limit: number;
  topic_total: number;
  question_total: number;
  topics: Array<{ id: string; title: string }>;
  students: TeacherFinalStudent[];
}

export async function loadTeacherFinalProgress(
  accessToken: string, courseId: string, offset = 0, cohortCode?: string
): Promise<TeacherFinalProgress> {
  const query = new URLSearchParams({ course_id: courseId, offset: String(offset), limit: "20" });
  if (cohortCode) query.set("cohort_code", cohortCode);
  return requestJson<TeacherFinalProgress>(`/api/v1/teacher/final-progress?${query}`, {}, accessToken);
}

export async function bindStudentRoster(
  accessToken: string, studentNumber: string, fullName: string
): Promise<void> {
  await requestJson<{ bound: boolean }>("/api/v1/auth/student-roster", {
    method: "POST",
    body: JSON.stringify({ student_number: studentNumber, full_name: fullName })
  }, accessToken);
}

export interface WithdrawalReceipt {
  consent_decision: string;
  deletion_request_id: string;
  deletion_request_status: string;
}

export interface LearningStageOverview {
  source_id: string;
  stage_order: number;
  chapter_order: number | null;
  chapter: string;
  difficulty_level: string;
  objective: string;
  question_count: number;
  retest_opportunities: number;
  attempts_used: number;
  latest_passed: boolean | null;
  retests_remaining: number;
}

export interface LearningContinueTarget {
  path_type: string;
  stage_source_id: string | null;
  knowledge_point_source_id: string | null;
  url: string;
}

export interface LearningChapterOverview {
  chapter_order: number | null;
  chapter: string;
  stage_source_ids: string[];
  knowledge_point_count: number;
}

export interface LearningOverview {
  course_id: string;
  course_code: string;
  course_title: string;
  content_version_id: string;
  content_version_label: string;
  access_mode: "published" | "preview";
  learning_access_mode?: "public" | "teacher_review_online" | "review_qa" | "content_under_review";
  /** Teacher review state for the current beginner/final-review version. */
  teacher_review_status?: "pending" | "approved" | null;
  /** Independent teacher review state for the isolated 408 version. */
  exam_408_teacher_review_status?: "pending" | "approved" | null;
  available_paths: string[];
  selected_learning_goal: string;
  continue_target: LearningContinueTarget | null;
  chapters: LearningChapterOverview[];
  stages: LearningStageOverview[];
  next_action?: LearningNextAction | null;
}

export interface LearningNextAction {
  kind: "resume" | "review" | "remediate" | "continue" | "next" | "start_first";
  title: string;
  reason: string;
  target_url: string;
}
export interface LessonPracticeEvidence {
  path_type?: string;
  content_version_label?: string;
  knowledge_point_source_id: string;
  title: string;
  target_url: string;
  completed_count: number;
  independent_transfer_count: number;
  delayed_review_count: number;
}

export interface CheckpointContext {
  course_id: string;
  content_version_id: string;
  course_path_binding_id: string;
  path_type: "beginner" | "final_review" | "exam_408";
  stage_source_id: string;
  knowledge_point_source_id: string;
}
export interface CheckpointAttempt extends CheckpointContext {
  client_event_id: string;
  block_source_id: string;
  selected: string;
  reflection: string;
  hints_used: number;
  explanation_viewed: boolean;
}
export interface CheckpointResult {
  event_id: string;
  block_source_id: string;
  selected: string;
  reflection: string;
  correct: boolean | null;
  independent: boolean;
  delayed_review_passed: boolean;
  practice_role: string;
  hints_used: number;
  explanation_viewed: boolean;
  submitted_at: string;
  incorrect_fields?: string[];
  question_fingerprint?: string | null;
}
export interface NumericCheckpointField {
  id: string;
  label: string;
  kind: "integer" | "integer_list";
  length: number;
  unit: "" | "B";
  placeholder: string;
  error_feedback: string;
}
export interface CheckpointHistoryItem {
  content_version_id: string;
  result: CheckpointResult;
}
export interface CheckpointProgress {
  attempts: CheckpointResult[];
  completed_count: number;
  independent_transfer_count: number;
  delayed_review_count: number;
  review_available_at: string | null;
  history?: CheckpointHistoryItem[];
  history_total?: number;
  history_incomplete?: boolean;
  seen_question_fingerprints?: string[];
}
export function submitCheckpoint(accessToken: string, payload: CheckpointAttempt): Promise<CheckpointResult> {
  return requestJson("/api/v1/learning/checkpoint-attempts", { method: "POST", body: JSON.stringify(payload) }, accessToken);
}
export function loadCheckpointProgress(accessToken: string, context: CheckpointContext): Promise<CheckpointProgress> {
  return requestJson(`/api/v1/learning/checkpoint-progress?${new URLSearchParams({ ...context })}`, {}, accessToken);
}
export interface ContentFeedback {
  id: string; course_id: string; content_version_id: string;
  course_path_binding_id: string; path_type: string;
  knowledge_point_source_id: string; block_source_id: string | null;
  category: string; message: string; submitted_at: string; status: string;
  resolution_note: string | null; corrected_content_version_id: string | null;
}
export interface ContentFeedbackList { items: ContentFeedback[]; next_cursor: string | null; correction_versions: Array<{id:string; label:string; path_type:string}> }
export interface LessonPracticeMetrics {
  course_id: string;
  first_lesson_started_count: number;
  first_lesson_completed_count: number;
  interpretation: string;
  points: Array<{knowledge_point_source_id: string; path_type: string; content_version_label: string;
    learner_count: number; transfer_attempted_count: number; independent_transfer_count: number;
    delayed_due_count: number; delayed_attempted_count: number; delayed_passed_count: number; wrong_attempt_count: number}>;
}
export function loadLessonPracticeMetrics(token: string, courseId: string): Promise<LessonPracticeMetrics> {
  return requestJson(`/api/v1/teacher/lesson-practice-metrics?${new URLSearchParams({course_id: courseId})}`, {}, token);
}
export interface ContentFeedbackSubmission extends CheckpointContext {
  client_event_id: string; block_source_id: string | null;
  category: 'knowledge' | 'answer' | 'unclear' | 'other'; message: string;
}
export function submitContentFeedback(token: string, payload: ContentFeedbackSubmission): Promise<ContentFeedback> {
  return requestJson('/api/v1/learning/content-feedback', { method: 'POST', body: JSON.stringify(payload) }, token);
}
export function loadMyContentFeedback(token: string, context: CheckpointContext): Promise<ContentFeedbackList> {
  return requestJson(`/api/v1/learning/content-feedback?${new URLSearchParams({...context, include_history: 'true'})}`, {}, token);
}
export function loadTeacherContentFeedback(token: string, courseId: string, cursor?: string | null): Promise<ContentFeedbackList> {
  return requestJson(`/api/v1/teacher/content-feedback?${new URLSearchParams({course_id:courseId, ...(cursor ? {cursor} : {})})}`, {}, token);
}
export interface ContentFeedbackDecision {
  client_event_id: string; action: 'clarified' | 'correction_planned' | 'corrected'; note: string;
  corrected_content_version_id?: string | null;
}
export function resolveContentFeedback(token: string, courseId: string, feedbackId: string, payload: ContentFeedbackDecision): Promise<ContentFeedback> {
  return requestJson(`/api/v1/teacher/content-feedback/${encodeURIComponent(feedbackId)}/resolve?course_id=${encodeURIComponent(courseId)}`, { method: 'POST', body: JSON.stringify(payload) }, token);
}

export interface LearningRecordSummary {
  stage_count: number;
  passed_stage_count: number;
  attempt_count: number;
  final_diagnosis_attempt_count: number;
  chapter_practice_attempt_count: number;
  evidenced_knowledge_point_count: number;
  open_wrong_question_count: number;
}

export interface LearningRecordChapter {
  chapter_order: number | null;
  chapter: string;
  knowledge_point_count: number;
  evidenced_knowledge_point_count: number;
  average_mastery: number | null;
  attempt_count: number;
  latest_score: number | null;
  weak_point_count: number;
}

export interface LearningRecordStage {
  source_id: string;
  stage_order: number;
  chapter: string;
  objective: string;
  attempts_used: number;
  latest_score: number | null;
  latest_passed: boolean | null;
  status:
    | "not_started"
    | "in_progress"
    | "needs_remediation"
    | "exhausted"
    | "passed";
  completed_at: string | null;
}

export interface LearningNextTask {
  kind:
    | "resume_stage"
    | "review_weak_point"
    | "start_stage"
    | "consolidate_point"
    | "review_route";
  title: string;
  reason: string;
  target_url: string;
}

export interface LearningRecordWeakPoint {
  knowledge_point_source_id: string;
  knowledge_point_name: string;
  chapter: string;
  difficulty: string | null;
  open_wrong_question_count: number;
  total_error_count: number;
  mastery: number | null;
  target_url: string;
  recommendation: string;
}

export interface LearningRecord {
  course_id: string;
  course_title: string;
  content_version_id: string;
  next_action?: LearningNextAction | null;
  lesson_practice?: LessonPracticeEvidence[];
  content_version_label: string;
  summary: LearningRecordSummary;
  chapters: LearningRecordChapter[];
  stages: LearningRecordStage[];
  weak_points: LearningRecordWeakPoint[];
  next_tasks: LearningNextTask[];
  algorithm_version:
    | "learning-record-v1"
    | "learning-record-v2"
    | "learning-record-v3";
}

export interface LearningReviewScheduleItem {
  course_id: string;
  course_title: string;
  content_version_label: string;
  content_version_is_current: boolean;
  knowledge_point_source_id: string;
  title: string;
  due_at: string;
  interval_days: number;
  target_url: string | null;
  unavailable_reason_code: "target_version_not_current" | null;
}

export interface LearningReviewScheduleList {
  items: LearningReviewScheduleItem[];
  algorithm_version: "review-ladder-v1";
}

export interface LearningHistoryAttempt {
  detail_url: string;
  stage_source_id: string;
  path_type: string;
  chapter: string;
  status: "in_progress" | "completed";
  content_version_id: string;
  content_version_label: string;
  content_version_is_current: boolean;
  attempt_number: number;
  question_count: number;
  score: number | null;
  passed: boolean | null;
  weak_chapters: string[];
  completed_at: string | null;
}

export interface LearningHistory {
  course_id: string;
  course_title: string;
  current_content_version_id: string;
  current_content_version_label: string;
  attempts: LearningHistoryAttempt[];
  algorithm_version: "learning-history-v1";
}

export interface WrongBookItem {
  entry_id: string;
  question_source_id: string;
  path_type: string;
  chapter: string;
  question_type: string;
  knowledge_point_source_ids: string[];
  knowledge_point_names: string[];
  prompt: string;
  options: unknown;
  response: unknown;
  standard_answer: string | null;
  explanation: string | null;
  error_count: number;
  status: string;
  last_error_reason: string | null;
  content_version_label: string;
  content_version_is_current: boolean;
  target_url: string | null;
}

export interface WrongBookList {
  course_id: string;
  items: WrongBookItem[];
}

export interface FinalReviewDiagnosis {
  status: "needs_diagnosis" | "in_progress" | "awaiting_review" | "ready";
  required_stage_count: number;
  completed_stage_count: number;
}

export interface FinalReviewAnchor {
  stage_source_id: string;
  stage_order: number;
  chapter: string;
  objective: string;
  status:
    | "not_started"
    | "in_progress"
    | "needs_remediation"
    | "exhausted"
    | "passed";
  latest_score: number | null;
}

export interface FinalReviewAction {
  kind:
    | "start_diagnosis"
    | "resume_diagnosis"
    | "review_weak_point"
    | "prepare_retest"
    | "continue_stage"
    | "consolidate_point"
    | "review_route";
  title: string;
  reason: string;
  target_url: string;
  stage_source_id: string | null;
}

export interface FinalReviewChapterPractice {
  chapter_order: number;
  chapter: string;
  available_question_count: number;
  minimum_question_count: number;
  difficulty_counts?: Record<string, number>;
  review_band_counts?: Record<string, number>;
  available: boolean;
}

export interface FinalReview {
  course_id: string;
  course_title: string;
  content_version_id: string;
  content_version_label: string;
  diagnosis: FinalReviewDiagnosis;
  anchors: FinalReviewAnchor[];
  actions: FinalReviewAction[];
  practice_chapters: FinalReviewChapterPractice[];
  diagnostic_question_count?: number;
  estimated_minutes?: number;
  algorithm_version: "final-review-v1" | "final-review-v2" | "final-review-v3";
}

export interface Exam408Point {
  source_id: string;
  name: string;
  target_url: string;
}

export interface Exam408Stage {
  source_id: string;
  stage_order: number;
  chapter_order: number;
  chapter: string;
  section_title: string | null;
  objective: string;
  question_count: number;
  points: Exam408Point[];
}

export interface Exam408 {
  course_id: string;
  course_title: string;
  content_version_id: string;
  course_path_binding_id?: string | null;
  content_version_label: string;
  access_mode: "public" | "teacher_review_online";
  prompt_family: "exam-408-isolated-v1";
  algorithm_version: "exam-408-v1";
  past_exam_index?: {
    year: number;
    source_url: string;
    available_count: number;
    questions: {
      number: number;
      question_type: "single_choice" | "comprehensive";
      source_url: string;
      source_id: string | null;
      learning_url: string | null;
      answer_verification_status?: "verified" | "disputed" | null;
    }[];
  }[];
  stages: Exam408Stage[];
}

export interface RoadmapPoint {
  source_id: string;
  name: string;
  learning_unit: string | null;
  position: number;
  learning_state: "not_started" | "current";
}

export interface RoadmapSegment {
  key: string;
  title: string;
  points: RoadmapPoint[];
}

export interface RoadmapEdge {
  source_id: string;
  from_source_id: string;
  to_source_id: string;
  kind: "formal" | "recommended" | "contains" | "confusable";
}

export interface StageNeighbor {
  source_id: string;
  chapter: string;
  objective: string;
}

export interface StageRoadmap {
  course_id: string;
  content_version_id: string;
  course_path_binding_id?: string | null;
  stage: LearningStageOverview;
  algorithm_version: string;
  ordered_source_ids: string[];
  segments: RoadmapSegment[];
  edges: RoadmapEdge[];
  previous_stage: StageNeighbor | null;
  next_stage: StageNeighbor | null;
}

export interface KnowledgePointNeighbor {
  source_id: string;
  name: string;
}

export interface KnowledgePointLessonNeighbor {
  stage_source_id: string;
  point_source_id: string;
  name: string;
}

export interface KnowledgePointLearningOrder {
  required_predecessors: KnowledgePointNeighbor[];
  recommended_predecessor: KnowledgePointNeighbor | null;
}

export interface ConfusablePoint {
  name: string;
  core_difference: string;
  current_point_explanation: string;
  counterpart_explanation: string;
  judgment_tip: string;
  source_reference: string;
  comparison_version: string;
}

export type TeachingContentBlockType =
  | "heading"
  | "paragraph"
  | "definition"
  | "bullet_list"
  | "numbered_list"
  | "formula"
  | "example"
  | "exam_tip"
  | "warning"
  | "image"
  | "table"
  | "summary";

export interface TeachingContentBlock {
  source_id: string;
  block_order: number;
  block_type: TeachingContentBlockType;
  title: string | null;
  text: string | null;
  payload: Record<string, unknown> | unknown[] | null;
  asset_source_id: string | null;
  asset_url: string | null;
  source_reference: string;
}

export interface PastExamVerificationSource {
  publisher: string;
  url: string;
  accessed_at: string;
  content_sha256: string;
}

export interface PastExamOriginalExplanation {
  answer_logic: string;
  decision_rule: string;
  option_analysis: Record<string, string>;
}

export interface PastExamTransferQuestion {
  prompt: string;
  options: Record<"A" | "B" | "C" | "D", string>;
  standard_answer: "A" | "B" | "C" | "D";
  explanation: string;
}

export interface PastExamQuestion {
  source_id: string;
  year: number;
  exam_question_number: number;
  question_type?: "single_choice" | "comprehensive";
  answer_verification_status?: "verified" | "disputed";
  answer_candidates?: string[];
  prompt: string;
  options: Record<string, string>;
  standard_answer: string;
  capability_tags: string[];
  question_sha256: string;
  verification_sources: PastExamVerificationSource[];
  provenance_kind?: "public_sources" | "supplied_documents";
  material_sources?: {
    title: string;
    role: "question" | "answer";
    document_sha256: string;
    document_page_count: number;
    pages: number[];
  }[];
  version_note?: string | null;
  prompt_blocks?: {
    kind: "paragraph" | "table" | "code" | "image";
    text?: string | null;
    headers?: string[];
    rows?: string[][];
    asset_url?: string | null;
  }[];
  subquestions?: {
    number: number;
    prompt: string;
    reference_answer: string;
    label?: string | null;
    checkpoints: string[];
  }[];
  original_explanation: PastExamOriginalExplanation;
  original_transfer_question?: PastExamTransferQuestion | null;
}

export interface PracticeReviewExplanation {
  answer_logic: string;
  option_analysis: Record<"A" | "B" | "C" | "D", string>;
}

export interface PracticeReviewQuestion {
  source_id: string;
  difficulty: string;
  prompt: string;
  options: Record<"A" | "B" | "C" | "D", string>;
  standard_answer: "A" | "B" | "C" | "D";
  misconception_tags: string[];
  original_explanation: PracticeReviewExplanation;
}

export interface KnowledgePointNavigation {
  course_id: string;
  content_version_id: string;
  course_path_binding_id?: string | null;
  content_version_label: string;
  access_mode: "public" | "teacher_review_online" | "review_qa";
  /** Review state for this already-selected path and content version. */
  teacher_review_status?: "pending" | "approved" | null;
  review_course_questions?: {
    source_id: string;
    source_type: string;
    question_type: string;
    prompt: string;
    options: Record<string, string>;
    option_text?: string | null;
    standard_answer: string | null;
    explanation: string | null;
  }[];
  stage_source_id: string;
  source_id: string;
  name: string;
  aliases: string[];
  chapter: string;
  learning_unit: string | null;
  position: number;
  source_reference: string;
  learning_objective: string | null;
  mastery_requirement: string | null;
  teaching_scope: string | null;
  beginner_explanation: string | null;
  reinforcement_explanation: string | null;
  exam_extension: string | null;
  teaching_blocks: TeachingContentBlock[];
  prerequisites?: Array<{ source_id: string; name: string; stage_source_id: string; explanation: string | null }>;
  past_exam_questions: PastExamQuestion[];
  review_practice_questions: PracticeReviewQuestion[];
  learning_order: KnowledgePointLearningOrder;
  confusable_points: ConfusablePoint[];
  previous_point: KnowledgePointNeighbor | null;
  next_point: KnowledgePointNeighbor | null;
  previous_lesson: KnowledgePointLessonNeighbor | null;
  next_lesson: KnowledgePointLessonNeighbor | null;
}

export interface KnowledgePointQaCitation {
  evidence_id: string;
  label: string;
  source_reference: string;
  content_version_label: string;
}

export interface KnowledgePointQaPreviousTurn {
  client_request_id: string;
  question: string;
}

export interface KnowledgePointQaRequest {
  course_id: string;
  content_version_id: string;
  course_path_binding_id?: string | null;
  stage_source_id: string;
  path_type: "beginner" | "final_review" | "exam_408";
  question: string;
  previous_turns?: KnowledgePointQaPreviousTurn[];
}

export interface KnowledgePointQaResponse {
  request_id: string;
  result:
    | "answered"
    | "partial"
    | "needs_clarification"
    | "redirected"
    | "blocked";
  answer: string | null;
  boundary_message: string | null;
  clarification_prompt: string | null;
  redirect_target: { name: string; url: string } | null;
  citations: KnowledgePointQaCitation[];
  content_version_id: string;
}

export interface KnowledgePointQaMemoryItem {
  interaction_id: string;
  client_request_id: string;
  knowledge_point_source_id: string | null;
  knowledge_point_title: string | null;
  chapter?: string | null;
  result: string | null;
  created_at: string;
  assistant_preview: string | null;
}

export interface KnowledgePointQaMemoryList {
  content_version_id: string;
  items: KnowledgePointQaMemoryItem[];
  next_offset?: number | null;
}

export interface LearningPositionUpdate {
  course_id: string;
  content_version_id: string;
  course_path_binding_id?: string | null;
  path_type: "beginner" | "final_review" | "exam_408";
  stage_source_id: string;
  knowledge_point_source_id: string;
  client_event_id: string;
}

export interface LearningPosition {
  path_id: string;
  event_id: string;
  path_type: string;
  stage_source_id: string;
  knowledge_point_source_id: string;
  target_url: string;
  algorithm_version: string;
}

export interface LearningSession {
  id: string;
  course_id: string;
  content_version_id: string;
  stage_source_id: string | null;
  status: string;
}

export interface StageAssembly {
  stage_attempt_id: string;
  attempt_number: number;
  blueprint_source_id: string;
  question_count: number;
  question_source_ids: string[];
  excluded_source_ids: string[];
  random_seed?: number;
  type_group_counts?: Record<string, number>;
  standardized_type_counts?: Record<string, number>;
  review_band_counts?: Record<string, number>;
  estimated_minutes?: number;
  composition_digest?: string;
  candidate_pool_identity?: Record<string, string>;
}

export interface StageQuestion {
  source_id: string;
  question_type: string;
  difficulty: string | null;
  prompt: string;
  options: unknown;
  response: unknown;
  review_status: string;
  score: number | null;
  correct: boolean | null;
  standard_answer?: string | null;
  explanation?: string | null;
  assets: StageAsset[];
}

export interface StageAsset {
  source_id: string;
  asset_type: string;
  variants: Array<"primary" | "supplemental">;
}

export interface StageAttemptDetail {
  stage_attempt_id: string;
  stage_source_id: string;
  blueprint_source_id?: string | null;
  content_version_id: string;
  content_version_label: string;
  content_version_is_current: boolean;
  attempt_number: number;
  question_count: number;
  questions: StageQuestion[];
  score: number | null;
  core_score: number | null;
  passed: boolean | null;
  weak_knowledge_point_source_ids: string[];
  weak_chapters?: string[];
  completed_at: string | null;
}

export interface AttemptResult {
  id: string;
  question_source_id: string;
  correct: boolean | null;
  score: number | null;
  review_status: string;
}

export interface WeaknessEvidence {
  knowledge_point_source_id: string;
  weighted_average_score: number;
  evidence_count: number;
  below_weakness_line_count: number;
}

export interface StageEvaluation {
  score: number;
  core_score: number | null;
  passed: boolean;
  weak_knowledge_point_source_ids: string[];
  weakness_evidence: WeaknessEvidence[];
  evaluation_version: string;
  retests_remaining: number;
}

export interface RemediationRoute {
  source_id: string;
  knowledge_point_source_id: string;
  knowledge_point_name: string;
  weakness_description: string;
  steps: string;
  completion_standard: string;
  retest_strategy: string;
  evidence: WeaknessEvidence | null;
}

export interface RemediationPlan {
  stage_attempt_id: string;
  stage_source_id: string;
  fallback_action: string;
  weak_knowledge_point_source_ids: string[];
  routes: RemediationRoute[];
  acknowledged: boolean;
}

export interface TeacherCourse {
  course_id: string;
  course_code: string;
  course_title: string;
  current_content_version_label: string | null;
  pending_mastery_inheritance_reviews: number;
}

export interface TeacherInboxItem {
  course_id: string;
  course_code: string;
  course_title: string;
  current_content_version_label: string | null;
  kind:
    | "mastery_inheritance_review"
    | "student_recheck_assignment"
    | "content_revision_handoff"
    | "question_grading_review";
  pending_count: number;
}

export interface QuestionGradingReview {
  question_attempt_id: string;
  course_id: string;
  stage_attempt_id: string;
  content_version_id: string;
  stage_source_id: string | null;
  question_source_id: string;
  prompt: string;
  response: unknown;
  rubric_points: unknown;
  provisional_score: number;
  feedback_codes: string[];
  scoring_version: string;
}

export interface QuestionGradingReviewResolve {
  decision: "approve_score" | "override_score";
  final_score: number;
  reason: string;
  request_id: string;
}

export interface QuestionGradingReviewPage {
  items: QuestionGradingReview[];
  next_cursor: string | null;
}

export interface TeacherCohortStatItem {
  cohort_code: string | null;
  enrolled_count: number;
}

export interface TeacherCohortStats {
  course_id: string;
  total_active_enrollments: number;
  cohorts: TeacherCohortStatItem[];
}

export interface MasteryInheritanceReview {
  review_key: string;
  course_id: string;
  source_content_version_id: string;
  source_content_version_label: string;
  target_content_version_id: string;
  target_content_version_label: string;
  source_knowledge_point_source_id: string | null;
  target_knowledge_point_source_id: string;
  target_knowledge_point_name: string;
  reason_code: string;
  rule_version: string;
  affected_learner_count: number;
}

export interface MasteryInheritanceReviewAcknowledgement {
  review_key: string;
  status: "acknowledged";
  reviewed_at: string;
}

export interface MasteryInheritanceReviewDispositionCreate {
  course_id: string;
  client_event_id: string;
  action: "none" | "student_recheck" | "content_revision";
  note: string | null;
  supersedes_disposition_id: string | null;
}

export interface MasteryInheritanceReviewDisposition {
  id: string;
  review_key: string;
  course_id: string;
  action: "none" | "student_recheck" | "content_revision";
  note: string | null;
  supersedes_disposition_id: string | null;
  decided_at: string;
}

export interface MasteryInheritanceRecheckAssignmentSummary {
  due_at: string;
  eligible_learner_count: number;
  assigned_learner_count: number;
  completed_learner_count: number;
  cancelled_learner_count: number;
  cancellation_reason_codes: Array<
    "disposition_superseded" | "target_version_not_current"
  >;
}

export interface MasteryInheritanceReviewDispositionHistoryEntry {
  action: "none" | "student_recheck" | "content_revision";
  note: string | null;
  status: "current" | "superseded";
  decided_at: string;
  recheck_assignment: MasteryInheritanceRecheckAssignmentSummary | null;
}

export interface MasteryInheritanceReviewDispositionHistory {
  review_key: string;
  source_content_version_label: string;
  target_content_version_label: string;
  target_knowledge_point_name: string;
  reason_code: string;
  dispositions: MasteryInheritanceReviewDispositionHistoryEntry[];
}

export interface MasteryInheritanceContentRevisionHandoff {
  review_key: string;
  course_id: string;
  source_content_version_id: string;
  source_content_version_label: string;
  revision_base_content_version_id: string;
  revision_base_content_version_label: string;
  source_knowledge_point_source_id: string | null;
  target_knowledge_point_source_id: string;
  target_knowledge_point_name: string;
  reason_code: string;
  rule_version: string;
  note: string | null;
  decided_at: string;
  status: "ready_for_source_package" | "stale_target_not_current";
}

export interface MasteryInheritanceRecheckAssignmentCreate {
  course_id: string;
  disposition_id: string;
  client_event_id: string;
  due_at: string;
}

export interface MasteryInheritanceRecheckAssignmentRun {
  id: string;
  review_key: string;
  disposition_id: string;
  course_id: string;
  target_content_version_id: string;
  target_knowledge_point_source_id: string;
  stage_source_id: string;
  due_at: string;
  status: "assigned";
  eligible_learner_count: number;
  assigned_learner_count: number;
  created_at: string;
}

export interface TeacherStudentRecheckPlan {
  review_key: string;
  disposition_id: string;
  source_content_version_label: string;
  target_content_version_label: string;
  target_knowledge_point_name: string;
  reason_code: string;
  eligible_learner_count: number;
  assigned_learner_count: number;
  completed_learner_count: number;
  cancelled_learner_count: number;
  due_at: string | null;
  status: "ready_to_assign" | "assigned" | "unavailable";
}

export interface StudentRecheckAssignment {
  course_id: string;
  course_title: string;
  content_version_label: string;
  knowledge_point_name: string;
  due_at: string;
  status: "assigned" | "completed" | "cancelled";
  target_url: string | null;
  cancellation_reason_code:
    | "disposition_superseded"
    | "target_version_not_current"
    | null;
}

const apiPrefix = (import.meta.env.VITE_API_PREFIX ?? "").replace(/\/$/, "");
const pilotTokenSessionKey = "os-agent:access-token";
let inMemoryPilotToken = "";

function normalizedApiDetail(raw: unknown): Record<string, unknown> {
  if (Array.isArray(raw)) {
    return { validation_issues: raw };
  }
  if (typeof raw === "object" && raw !== null) {
    return raw as Record<string, unknown>;
  }
  return {};
}

function pilotSessionStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export class ApiError extends Error {
  status: number;
  code: string;
  detail: Record<string, unknown>;
  retryAfterSeconds: number | null;

  constructor(
    status: number,
    code: string,
    detail: Record<string, unknown>,
    retryAfterSeconds: number | null = null
  ) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

export function apiValidationMessage(
  error: ApiError,
  field?: string
): string | null {
  const issues = error.detail.validation_issues;
  if (!Array.isArray(issues)) return null;
  for (const issue of issues) {
    if (typeof issue !== "object" || issue === null) continue;
    const record = issue as Record<string, unknown>;
    const location = record.loc;
    if (field && (!Array.isArray(location) || !location.includes(field))) {
      continue;
    }
    if (typeof record.msg !== "string") continue;
    const message = record.msg.replace(/^Value error,\s*/i, "").trim();
    if (message) return message;
  }
  return null;
}

function retryAfterSeconds(response: Response): number | null {
  const raw = response.headers.get("Retry-After");
  if (raw === null) return null;
  const parsed = Number(raw);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}

function interruptedRequest(error: unknown): never {
  if (error instanceof TypeError) {
    throw new Error("网络请求中断，请检查连接后重试。");
  }
  throw error;
}

function fetchApi(
  input: RequestInfo | URL,
  options?: RequestInit
): Promise<Response> {
  const authorization = new Headers(options?.headers).get("Authorization") ?? "";
  const session = captureSessionRequest(authorization.startsWith("Bearer ") ? authorization.slice(7) : "");
  if (session?.expired) return Promise.reject(new ApiError(401, "invalid_access_token", {}));
  return fetch(input, options).then(response => {
    if (response.status === 401) expireSessionRequest(session);
    return response;
  }).catch(interruptedRequest);
}

export async function libraryRequest<T>(token:string,scope:string,action:string,body?:unknown):Promise<T>{
  const root="/api/v1/course-library/"+encodeURIComponent(scope)+"/";
  if(body instanceof File){
    const response=await fetchApi(apiPrefix+root+"file?name="+encodeURIComponent(body.name),{
      method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/octet-stream"},body
    });
    if(!response.ok)throw new Error("文件读取失败");
    return response.json();
  }
  return requestJson<T>(root+action,body===undefined?{}:{method:"POST",body:JSON.stringify(body)},token);
}

async function requestJson<T>(
  path: string,
  options: RequestInit = {},
  accessToken?: string
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  if (options.body) headers.set("Content-Type", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetchApi(`${apiPrefix}${path}`, {
    ...options,
    headers
  });
  if (!response.ok) {
    const fallback = `${response.status} ${response.statusText}`;
    const contentType = response.headers.get("Content-Type") ?? "";
    if (!contentType.includes("application/json")) {
      throw new ApiError(
        response.status,
        fallback,
        {},
        retryAfterSeconds(response)
      );
    }
    let detail: Record<string, unknown> = {};
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = normalizedApiDetail(body.detail);
    } catch {
      // unsupported or empty JSON body; keep void detail
    }
    const code =
      typeof detail.code === "string"
        ? detail.code
        : Array.isArray(detail.validation_issues)
          ? "request_validation_error"
          : fallback;
    throw new ApiError(response.status, code, detail, retryAfterSeconds(response));
  }
  return (await response.json().catch(interruptedRequest)) as T;
}

async function requestEmpty(
  path: string,
  options: RequestInit = {},
  accessToken?: string
): Promise<void> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body) headers.set("Content-Type", "application/json");
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const response = await fetchApi(`${apiPrefix}${path}`, {
    ...options,
    headers
  });
  // 后端部分"空响应"端点返回 200/201(如 send-code 的 {"sent":true}), 标准成功段全部放行。
  if (response.ok) return;
  const fallback = `${response.status} ${response.statusText}`;
  let code = fallback;
  let detail: Record<string, unknown> = {};
  const contentType = response.headers.get("Content-Type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      const body = (await response.json()) as { detail?: unknown };
      detail = normalizedApiDetail(body.detail);
      if (typeof detail.code === "string") code = detail.code;
      else if (Array.isArray(detail.validation_issues)) {
        code = "request_validation_error";
      }
    } catch {
      // non-JSON or empty body; keep status fallback
    }
  }
  throw new ApiError(response.status, code, detail, retryAfterSeconds(response));
}

export function readStoredPilotToken(): string {
  let stored = "";
  try {
    stored = pilotSessionStorage()?.getItem(pilotTokenSessionKey)?.trim() ?? "";
  } catch {
    return inMemoryPilotToken;
  }
  if (stored) inMemoryPilotToken = stored;
  return stored || inMemoryPilotToken;
}

export function storePilotToken(accessToken: string, options: { preserveDrafts?: boolean } = {}): void {
  const normalized = accessToken.trim();
  inMemoryPilotToken = normalized;
  const storage = pilotSessionStorage();
  if (!storage) return;
  try {
    if (normalized) storage.setItem(pilotTokenSessionKey, normalized);
    else {
      storage.removeItem(pilotTokenSessionKey);
      for (let index = storage.length - 1; index >= 0; index -= 1) {
        const key = storage.key(index);
        if (!options.preserveDrafts && key?.startsWith("os-agent:practice-draft:")) storage.removeItem(key);
      }
    }
  } catch {
    // Storage can be unavailable in hardened browser modes; memory remains usable.
  }
}

export async function loadSystemState(): Promise<{
  live: Health;
  ready: Health;
  capabilities: Capabilities;
}> {
  const [live, ready, capabilities] = await Promise.all([
    requestJson<Health>("/health/live"),
    requestJson<Health>("/health/ready"),
    requestJson<Capabilities>("/api/v1/system/capabilities")
  ]);
  return { live, ready, capabilities };
}

export async function loadPilotOnboarding(
  accessToken: string
): Promise<{ policy: PilotPolicy; status: PilotStatus }> {
  const [policy, status] = await Promise.all([
    requestJson<PilotPolicy>("/api/v1/pilot/policy", {}, accessToken),
    requestJson<PilotStatus>("/api/v1/pilot/status", {}, accessToken)
  ]);
  return { policy, status };
}

export async function sendVerificationCode(
  email: string
): Promise<void> {
  await requestEmpty("/api/v1/auth/send-code", {
    method: "POST",
    body: JSON.stringify({ email })
  });
}

export async function sendPasswordResetCode(email: string): Promise<void> {
  await requestEmpty("/api/v1/auth/password-reset/send-code", {
    method: "POST",
    body: JSON.stringify({ email })
  });
}

export async function confirmPasswordReset(payload: {
  email: string;
  email_code: string;
  new_password: string;
}): Promise<void> {
  await requestEmpty("/api/v1/auth/password-reset/confirm", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export interface RegisterPayload {
  email: string;
  email_code: string;
  password: string;
  course_code: string;
  student_number?: string;
  full_name?: string;
  consent_version?: string;
  policy_sha256?: string;
  accepted?: boolean;
}

export type RegistrationPolicy = { required: false } | {
  required: true;
  consent_version: string;
  policy_sha256: string;
  document: string;
};

export async function loadRegistrationPolicy(): Promise<RegistrationPolicy> {
  return requestJson<RegistrationPolicy>("/api/v1/auth/registration-policy");
}

export interface RegisterResult {
  user_id: string;
  email: string;
  scope_type: string;
  scope_id: string | null;
  access_token: string;
  expires_at: string;
  roles: string[];
}

export async function registerAccount(
  payload: RegisterPayload
): Promise<RegisterResult> {
  return requestJson<RegisterResult>("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface LoginResult {
  user_id: string;
  email: string;
  access_token: string;
  expires_at: string;
  roles: string[];
}

export interface AccountSession {
  user_id: string;
  email: string | null;
  roles: string[];
}

export async function loadAccountSession(
  accessToken: string
): Promise<AccountSession> {
  return requestJson<AccountSession>(
    "/api/v1/auth/session",
    {},
    accessToken
  );
}

export function enterSampleCourse(): Promise<LoginResult> {
  return requestJson<LoginResult>("/api/local/guest", {
    method: "POST", headers: { "X-Local-Course": "start" }
  });
}

export async function loginAccount(
  payload: LoginPayload
): Promise<LoginResult> {
  return requestJson<LoginResult>("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export interface GrantRolePayload {
  email: string;
  role: "student" | "teacher" | "admin";
  scope_type: "system" | "course";
  scope_id?: string | null;
}

export interface GrantRoleResult {
  user_id: string;
  email: string;
  role: string;
  scope_type: string;
  scope_id: string | null;
}

export async function grantRole(
  payload: GrantRolePayload,
  accessToken: string
): Promise<GrantRoleResult> {
  return requestJson<GrantRoleResult>(
    "/api/v1/admin/roles/grant",
    {
      method: "POST",
      body: JSON.stringify(payload)
    },
    accessToken
  );
}

export async function changePassword(
  accessToken: string,
  currentPassword: string,
  newPassword: string
): Promise<void> {
  await requestJson(
    "/api/v1/auth/change-password",
    {
      method: "POST",
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword
      })
    },
    accessToken
  );
}

export async function postLogout(accessToken: string): Promise<void> {
  await requestEmpty("/api/v1/auth/logout", { method: "POST" }, accessToken);
}

export async function grantPilotConsent(
  accessToken: string,
  policy: PilotPolicy
): Promise<void> {
  await requestJson(
    "/api/v1/pilot/consents",
    {
      method: "POST",
      body: JSON.stringify({
        consent_version: policy.consent_version,
        policy_sha256: policy.policy_sha256,
        accepted: true
      })
    },
    accessToken
  );
}

export async function withdrawPilotConsent(
  accessToken: string
): Promise<WithdrawalReceipt> {
  return requestJson<WithdrawalReceipt>(
    "/api/v1/pilot/withdrawals",
    {
      method: "POST",
      body: JSON.stringify({ delete_data: true })
    },
    accessToken
  );
}

export async function loadLearningOverview(
  accessToken: string
): Promise<LearningOverview[]> {
  return requestJson<LearningOverview[]>(
    "/api/v1/learning/overview",
    {},
    accessToken
  );
}

export async function loadLearningRecord(
  accessToken: string,
  courseId: string
): Promise<LearningRecord> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<LearningRecord>(
    `/api/v1/learning/record?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadLearningReviewSchedules(
  accessToken: string,
  courseId?: string
): Promise<LearningReviewScheduleList> {
  const query = courseId
    ? `?${new URLSearchParams({ course_id: courseId }).toString()}`
    : "";
  return requestJson<LearningReviewScheduleList>(
    `/api/v1/learning/review-schedules${query}`,
    {},
    accessToken
  );
}

export async function loadLearningHistory(
  accessToken: string,
  courseId: string
): Promise<LearningHistory> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<LearningHistory>(
    `/api/v1/learning/history?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadWrongBook(
  accessToken: string,
  courseId: string
): Promise<WrongBookList> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<WrongBookList>(
    `/api/v1/learning/wrong-book?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadFinalReview(
  accessToken: string,
  courseId: string
): Promise<FinalReview> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<FinalReview>(
    `/api/v1/learning/final-review?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadExam408(
  accessToken: string,
  courseId: string
): Promise<Exam408> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<Exam408>(
    `/api/v1/learning/exam-408?${query.toString()}`,
    {},
    accessToken
  );
}

export type ExamTrainingPromptBlock = NonNullable<PastExamQuestion["prompt_blocks"]>[number];
export type ExamTrainingQuestion = {
  source_id: string;
  year: number;
  number: number;
  question_type: "single_choice" | "comprehensive";
  topic: string | null;
  prompt: string;
  options: Record<string, string> | null;
  parts: Array<{ number: number; label: string; prompt: string }>;
  prompt_blocks?: ExamTrainingPromptBlock[];
  figures: Array<{ asset_source_id: string; asset_sha256: string; asset_url?: string }>;
  answer_status: string;
  point_source_id?: string | null;
  learning_url?: string | null;
  point_url?: string | null;
  content_version_id?: string;
  question_sha256?: string | null;
  verification_parts?: number[];
  source_reference?: string | null;
  standard_answer?: string | null;
  reference_explanation?: unknown;
};
export type ExamTrainingCatalog = {
  course_id: string;
  content_version_id: string;
  questions: ExamTrainingQuestion[];
  exam_feedback_enabled?: boolean;
  daily_limit?: number;
  exam_feedback_daily_limit?: number;
  frequency_windows?: Array<{
    label: string; start_year: number; end_year: number; question_count: number;
    single_choice_count: number; comprehensive_count: number;
    topic_counts: Array<{ topic: string; count: number }>; scope_note: string;
  }>;
};
export type ExamPartResponse = { response: string; skipped: boolean };
export type ExamTrainingResponse = string | Record<string, ExamPartResponse> | null;
export type ExamTrainingResultQuestion = {
  source_id: string;
  question_type: string;
  response: ExamTrainingResponse;
  skipped: boolean;
  status: string;
  correct: boolean | null;
  standard_answer: string | null;
  reference_explanation: PastExamQuestion["original_explanation"] | null;
  subquestions?: NonNullable<PastExamQuestion["subquestions"]>;
  point_source_id?: string | null;
  learning_url?: string | null;
  review_positions?: Array<{ parts: number[]; kind?: "course" | "reference"; point_source_id?: string; lesson_title: string;
    method: string; focus: string; block_source_id?: string; url: string }>;
};
export type ExamTrainingSubmission = {
  id: string;
  revision: number;
  submitted_at: string;
  result: { questions: ExamTrainingResultQuestion[]; formal_score: null };
  reference_viewed?: Record<string, string | boolean>;
  ai_assisted?: boolean;
  self_reviews?: Record<string, { note: string; marked_comp: boolean }>;
  previous_submission_id?: string | null;
  feedback_interactions?: Array<{ id: string; status: string; source_ids: string[] }>;
};
export type ExamTrainingAttempt = {
  id: string;
  course_id: string;
  content_version_id: string;
  mode: "year" | "topic" | "question";
  year: number | null;
  topic: string | null;
  revision: number;
  status: string;
  is_historical?: boolean;
  read_only?: boolean;
  questions: ExamTrainingQuestion[];
  drafts: Array<{ source_id: string; revision: number; response: ExamTrainingResponse; skipped: boolean }>;
  submissions: ExamTrainingSubmission[];
};
export type ExamTrainingAttemptSummary = Pick<ExamTrainingAttempt, "id" | "content_version_id" | "mode" | "year" | "topic" | "revision" | "status"> & {
  created_at?: string;
  is_historical?: boolean;
};
export type ExamTrainingReviewItem = {
  id: string;
  submission_id: string;
  attempt_id?: string;
  content_version_id?: string;
  question_source_id: string;
  item_type: string;
  reason: string;
  remediation_url: string | null;
  previous_submission_id: string | null;
  status: string;
};
export type ExamProgramPartVerification = {
  number: number;
  policy_version: "exam-program-verification-v1";
  origin: "program";
  status: "verified_scoped" | "counterexample" | "partial" | "unsupported";
  facts: string[];
  scope: string[];
  assumptions: string[];
  counterexample: string[];
  state_count: number;
  formal_score: null;
};
export type ExamProgramQuestionVerification = {
  policy_version: "exam-program-verification-v1";
  source_id: string;
  origin: "program";
  status: ExamProgramPartVerification["status"];
  parts: ExamProgramPartVerification[];
  coverage_note: string;
  formal_score: null;
};
export type ExamProgramVerification = {
  schema_version: "exam-program-verification-v1";
  submission_id: string;
  content_version_id: string;
  revision: number;
  model_called: false;
  formal_score: null;
  questions: ExamProgramQuestionVerification[];
};
export type ExamTrainingFeedback = {
  interaction_id: string;
  status: string;
  result: {
    schema_version: "exam-answer-feedback-v1";
    publication_policy?: "exam-program-verification-v1";
    model_text_published?: false;
    points: Array<{
      source_id: string;
      completed_points: string[];
      missing_problems: string[];
      reasons: string[];
      next_step: string;
      evidence_refs: string[];
      uncertainty?: string;
      verification?: ExamProgramQuestionVerification;
    }>;
  } | null;
};

const examTrainingPath = "/api/v1/learning/exam-408";
export function loadExamTrainingCatalog(accessToken: string, courseId: string): Promise<ExamTrainingCatalog> {
  return requestJson(`${examTrainingPath}/catalog?${new URLSearchParams({ course_id: courseId })}`, {}, accessToken);
}
export function listExamTrainingAttempts(accessToken: string, courseId: string): Promise<{ items: ExamTrainingAttemptSummary[] }> {
  return requestJson(`${examTrainingPath}/practice-attempts?${new URLSearchParams({ course_id: courseId })}`, {}, accessToken);
}
export function createExamTrainingAttempt(accessToken: string, command: {
  course_id: string; content_version_id: string; mode: "year" | "topic" | "question";
  year?: number; topic?: string; question_source_id?: string; retry_of_submission_id?: string;
  question_type?: "single_choice" | "comprehensive"; answer_status?: "verified" | "disputed";
}): Promise<ExamTrainingAttempt> {
  return requestJson(`${examTrainingPath}/practice-attempts`, { method: "POST", body: JSON.stringify(command) }, accessToken);
}
export function loadExamTrainingAttempt(accessToken: string, attemptId: string): Promise<ExamTrainingAttempt> {
  return requestJson(`${examTrainingPath}/practice-attempts/${encodeURIComponent(attemptId)}`, {}, accessToken);
}
export function saveExamTrainingDraft(accessToken: string, attemptId: string, sourceId: string, command: {
  expected_revision: number; response: ExamTrainingResponse; skipped: boolean;
}): Promise<{ attempt_id: string; revision: number; status: string }> {
  return requestJson(`${examTrainingPath}/practice-attempts/${encodeURIComponent(attemptId)}/answers/${encodeURIComponent(sourceId)}/draft`, { method: "PUT", body: JSON.stringify(command) }, accessToken);
}
export function submitExamTraining(accessToken: string, attemptId: string, command: {
  expected_revision: number; question_source_ids: string[];
}, requestId: string): Promise<{ submission_id: string; questions: ExamTrainingResultQuestion[] }> {
  return requestJson(`${examTrainingPath}/practice-attempts/${encodeURIComponent(attemptId)}/submit`, {
    method: "POST", body: JSON.stringify(command), headers: { "Idempotency-Key": requestId }
  }, accessToken);
}
export function selfReviewExamTraining(accessToken: string, submissionId: string, command: {
  question_source_id: string; marked_comp: boolean; note: string;
}): Promise<{ marked_comp: boolean }> {
  return requestJson(`${examTrainingPath}/submissions/${encodeURIComponent(submissionId)}/self-review`, { method: "POST", body: JSON.stringify(command) }, accessToken);
}
export function markExamTrainingReferenceViewed(accessToken: string, submissionId: string, sourceId: string): Promise<{ reference_viewed: boolean }> {
  return requestJson(`${examTrainingPath}/submissions/${encodeURIComponent(submissionId)}/reference-view`, {
    method: "POST", body: JSON.stringify({ question_source_id: sourceId })
  }, accessToken);
}
export function loadExamTrainingReviewItems(accessToken: string, courseId: string): Promise<{ items: ExamTrainingReviewItem[] }> {
  return requestJson(`${examTrainingPath}/review-items?${new URLSearchParams({ course_id: courseId })}`, {}, accessToken);
}
export function requestExamTrainingFeedback(accessToken: string, submissionId: string, sourceId: string, requestId: string): Promise<ExamTrainingFeedback> {
  return requestJson(`${examTrainingPath}/submissions/${encodeURIComponent(submissionId)}/feedback`, {
    method: "POST", body: JSON.stringify({ question_source_ids: [sourceId] }), headers: { "Idempotency-Key": requestId }
  }, accessToken);
}
export function loadExamTrainingFeedback(accessToken: string, interactionId: string): Promise<ExamTrainingFeedback> {
  return requestJson(`${examTrainingPath}/feedback/${encodeURIComponent(interactionId)}`, {}, accessToken);
}
export function loadExamProgramVerification(accessToken: string, submissionId: string, sourceId: string): Promise<ExamProgramVerification> {
  return requestJson(`${examTrainingPath}/submissions/${encodeURIComponent(submissionId)}/verification?${new URLSearchParams({ question_source_id: sourceId })}`, {}, accessToken);
}

export async function loadStageRoadmap(
  accessToken: string,
  stageSourceId: string,
  courseId: string,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner"
): Promise<StageRoadmap> {
  const query = new URLSearchParams({ course_id: courseId });
  if (pathType !== "beginner") query.set("path_type", pathType);
  return requestJson<StageRoadmap>(
    `/api/v1/learning/stages/${encodeURIComponent(
      stageSourceId
    )}/roadmap?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadKnowledgePoint(
  accessToken: string,
  pointSourceId: string,
  courseId: string,
  stageSourceId: string,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner"
): Promise<KnowledgePointNavigation> {
  const query = new URLSearchParams({
    course_id: courseId,
    stage_source_id: stageSourceId,
    path_type: pathType
  });
  return requestJson<KnowledgePointNavigation>(
    `/api/v1/learning/knowledge-points/${encodeURIComponent(
      pointSourceId
    )}?${query.toString()}`,
    {},
    accessToken
  );
}

function knowledgePointAssetPath(assetUrl: string): string {
  const localOrigin = "https://os-agent.invalid";
  const parsed = new URL(assetUrl, localOrigin);
  const allowedPath =
    /^\/api\/v1\/learning\/(?:knowledge-points\/[^/?#]+\/assets\/[^/?#]+|exam-408\/practice-attempts\/[^/?#]+\/assets\/[^/?#]+)$/;
  if (
    parsed.origin !== localOrigin ||
    !allowedPath.test(parsed.pathname) ||
    parsed.hash
  ) {
    throw new ApiError(400, "knowledge_point_asset_url_invalid", {});
  }
  return `${parsed.pathname}${parsed.search}`;
}

export async function loadKnowledgePointAsset(
  accessToken: string,
  assetUrl: string
): Promise<Blob> {
  const path = knowledgePointAssetPath(assetUrl);
  const response = await fetchApi(`${apiPrefix}${path}`, {
    headers: {
      Accept: "image/png, image/jpeg, image/webp",
      Authorization: `Bearer ${accessToken}`
    }
  });
  if (!response.ok) {
    throw new ApiError(
      response.status,
      "knowledge_point_asset_not_found",
      {},
      retryAfterSeconds(response)
    );
  }
  const contentType = response.headers.get("Content-Type") ?? "";
  if (!new Set(["image/png", "image/jpeg", "image/webp"]).has(contentType)) {
    throw new ApiError(502, "knowledge_point_asset_media_type_invalid", {});
  }
  return response.blob().catch(interruptedRequest);
}

export async function askKnowledgePointQuestion(
  accessToken: string,
  pointSourceId: string,
  clientRequestId: string,
  payload: KnowledgePointQaRequest,
  signal?: AbortSignal
): Promise<KnowledgePointQaResponse> {
  return requestJson<KnowledgePointQaResponse>(
    `/api/v1/learning/knowledge-points/${encodeURIComponent(
      pointSourceId
    )}/qa`,
    {
      method: "POST",
      headers: { "Idempotency-Key": clientRequestId },
      body: JSON.stringify(payload),
      signal
    },
    accessToken
  );
}

export async function coachResponse(accessToken:string, page:import("./courseAgentContext").AgentPage,
  task:import("./coach").Challenge, signal:AbortSignal) {
  const response = await fetchApi(`${apiPrefix}/api/v1/learning/global-qa/tools/coach`,{
    method:"POST", headers:{"Content-Type":"application/json",Authorization:"Bearer "+accessToken},
    body:JSON.stringify({page,task}),signal
  });
  if(!response.ok || !response.body) throw new ApiError(response.status,"coach_unavailable",{});
  return response.body;
}

export async function courseAgentRequest<T>(
  accessToken: string, endpoint: string, payload: unknown,
  options: { method?: "POST" | "PATCH"; requestId?: string; signal?: AbortSignal; imageTicket?: string } = {}
): Promise<T> {
  if (!/^[a-z0-9/-]+$/i.test(endpoint) || endpoint.includes("..")) throw new Error("Invalid agent endpoint");
  return requestJson<T>(`/api/v1/learning/global-qa/${endpoint}`, {
    method: options.method ?? "POST",
    body: JSON.stringify(payload),
    ...(options.requestId ? { headers: { "Idempotency-Key": options.requestId,
      ...(options.imageTicket && endpoint==="ask-image" ? {
        "X-Image-Confirmation":options.imageTicket, "Accept":"application/json; worksheets=2"
      } : {}) } } : {}),
    signal: options.signal
  }, accessToken);
}

export async function listKnowledgePointQaMemory(
  accessToken: string,
  courseId: string,
  contentVersionId: string,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner",
  options: {
    chapter?: string;
    pointSourceId?: string;
    keyword?: string;
    offset?: number;
    limit?: number;
  } = {}
): Promise<KnowledgePointQaMemoryList> {
  const query = new URLSearchParams({
    course_id: courseId,
    content_version_id: contentVersionId,
    path_type: pathType
  });
  if (options.chapter) query.set("chapter", options.chapter);
  if (options.pointSourceId) query.set("point_source_id", options.pointSourceId);
  if (options.keyword) query.set("keyword", options.keyword);
  if (options.offset !== undefined) query.set("offset", String(options.offset));
  if (options.limit !== undefined) query.set("limit", String(options.limit));
  return requestJson<KnowledgePointQaMemoryList>(
    `/api/v1/learning/qa/memory?${query.toString()}`,
    {},
    accessToken
  );
}

export async function readKnowledgePointQaMemory(
  accessToken: string,
  interactionId: string,
  courseId: string,
  contentVersionId: string,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner"
): Promise<KnowledgePointQaResponse> {
  const query = new URLSearchParams({
    course_id: courseId, content_version_id: contentVersionId, path_type: pathType
  });
  return requestJson<KnowledgePointQaResponse>(
    `/api/v1/learning/qa/memory/${encodeURIComponent(interactionId)}?${query}`,
    {}, accessToken
  );
}

export async function forgetKnowledgePointQaMemory(
  accessToken: string,
  interactionId: string,
  courseId: string,
  contentVersionId: string,
  pathType: "beginner" | "final_review" | "exam_408" = "beginner"
): Promise<void> {
  const query = new URLSearchParams({
    course_id: courseId,
    content_version_id: contentVersionId,
    path_type: pathType
  });
  await requestEmpty(
    `/api/v1/learning/qa/memory/${encodeURIComponent(interactionId)}?${query.toString()}`,
    { method: "DELETE" },
    accessToken
  );
}

export async function askLearningRecordQuestion(
  accessToken: string,
  clientRequestId: string,
  payload: { course_id: string; question: string },
  signal?: AbortSignal
): Promise<KnowledgePointQaResponse> {
  return requestJson<KnowledgePointQaResponse>(
    "/api/v1/learning/record/qa",
    {
      method: "POST",
      headers: { "Idempotency-Key": clientRequestId },
      body: JSON.stringify(payload),
      signal
    },
    accessToken
  );
}

export async function askLearningRecordCourseQuestion(
  accessToken: string,
  clientRequestId: string,
  payload: { course_id: string; question: string },
  signal?: AbortSignal
): Promise<KnowledgePointQaResponse> {
  return requestJson<KnowledgePointQaResponse>(
    "/api/v1/learning/record/course-qa",
    {
      method: "POST",
      headers: { "Idempotency-Key": clientRequestId },
      body: JSON.stringify(payload),
      signal
    },
    accessToken
  );
}

export async function saveLearningPosition(
  accessToken: string,
  payload: LearningPositionUpdate
): Promise<LearningPosition> {
  return requestJson<LearningPosition>(
    "/api/v1/learning/position",
    {
      method: "PUT",
      body: JSON.stringify(payload)
    },
    accessToken
  );
}

export async function createLearningSession(
  accessToken: string,
  course: LearningOverview,
  stage: LearningStageOverview,
  learningPathId?: string
): Promise<LearningSession> {
  return requestJson<LearningSession>(
    "/api/v1/learning/sessions",
    {
      method: "POST",
      body: JSON.stringify({
        course_id: course.course_id,
        content_version_id: course.content_version_id,
        ...(learningPathId ? { learning_path_id: learningPathId } : {}),
        stage_source_id: stage.source_id,
        current_chapter: stage.chapter
      })
    },
    accessToken
  );
}

export async function assembleStage(
  accessToken: string,
  sessionId: string,
  stageSourceId: string,
  options?: { chapterOrder: number; questionCount: number },
  clientRequestId?: string
): Promise<StageAssembly> {
  let channel: BroadcastChannel | null = null;
  try {
    if (typeof BroadcastChannel !== "undefined") channel = new BroadcastChannel("os-agent:assessment-started");
  } catch { channel = null; }
  const notify = (state: "pending" | "started" | "uncertain") => {
    try {
      window.dispatchEvent(new Event(`os-agent:assessment-${state}`));
      channel?.postMessage(state);
    } catch { /* Visibility and focus still trigger a server recheck. */ }
  };
  notify("pending");
  try {
    const result = await requestJson<StageAssembly>(
    "/api/v1/stages/assemble",
    {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        stage_source_id: stageSourceId,
        chapter_order: options?.chapterOrder,
        question_count: options?.questionCount,
        // The deployed R16 schema rejects unknown properties. It identifies
        // an open assessment by session and stage, including on recovery.
        client_request_id: import.meta.env.VITE_OS_API_CONTRACT === "production-r16" ? undefined : clientRequestId
      })
    },
    accessToken
    );
    notify("started");
    return result;
  } catch (error) {
    notify("uncertain");
    throw error;
  } finally {
    channel?.close();
  }
}

export async function fenceStageAssembly(
  accessToken: string, sessionId: string, stageSourceId: string,
  options: { chapterOrder: number; questionCount: number } | undefined, clientRequestId: string
): Promise<{ status: "cancelled" } | { status: "assembled"; stage_attempt_id: string }> {
  return requestJson("/api/v1/stages/assemble/fence", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, stage_source_id: stageSourceId,
      chapter_order: options?.chapterOrder, question_count: options?.questionCount,
      client_request_id: clientRequestId })
  }, accessToken);
}

export async function loadStageAttempt(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string
): Promise<StageAttemptDetail> {
  return requestJson<StageAttemptDetail>(
    `/api/v1/learning/sessions/${encodeURIComponent(
      sessionId
    )}/stage-attempts/${encodeURIComponent(stageAttemptId)}`,
    {},
    accessToken
  );
}

export async function loadQuestionAsset(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string,
  questionSourceId: string,
  assetSourceId: string,
  variant: "primary" | "supplemental"
): Promise<{ blob: Blob; contentType: string }> {
  const path =
    `/api/v1/learning/sessions/${encodeURIComponent(sessionId)}` +
    `/stage-attempts/${encodeURIComponent(stageAttemptId)}` +
    `/questions/${encodeURIComponent(questionSourceId)}` +
    `/assets/${encodeURIComponent(assetSourceId)}/${variant}`;
  const response = await fetchApi(`${apiPrefix}${path}`, {
    headers: {
      Accept: "*/*",
      Authorization: `Bearer ${accessToken}`
    }
  });
  if (!response.ok) {
    let detail: Record<string, unknown> = {};
    try {
      const body = (await response.json()) as {
        detail?: Record<string, unknown>;
      };
      detail = body.detail ?? {};
    } catch {
      detail = {};
    }
    const code =
      typeof detail.code === "string"
        ? detail.code
        : `${response.status} ${response.statusText}`;
    throw new ApiError(response.status, code, detail);
  }
  return {
    blob: await response.blob().catch(interruptedRequest),
    contentType: response.headers.get("Content-Type") ?? "application/octet-stream"
  };
}

export async function submitQuestionAttempt(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string,
  questionSourceId: string,
  response: string,
  clientEventId: string,
  confidence?: number
): Promise<AttemptResult> {
  return requestJson<AttemptResult>(
    `/api/v1/learning/sessions/${encodeURIComponent(sessionId)}/attempts`,
    {
      method: "POST",
      body: JSON.stringify({
        client_event_id: clientEventId,
        stage_attempt_id: stageAttemptId,
        question_source_id: questionSourceId,
        response,
        ...(confidence === undefined ? {} : { confidence })
      })
    },
    accessToken
  );
}

export async function evaluateStage(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string
): Promise<StageEvaluation> {
  return requestJson<StageEvaluation>(
    "/api/v1/stages/evaluate",
    {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        stage_attempt_id: stageAttemptId
      })
    },
    accessToken
  );
}

export async function loadRemediationPlan(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string
): Promise<RemediationPlan> {
  return requestJson<RemediationPlan>(
    `/api/v1/learning/sessions/${encodeURIComponent(
      sessionId
    )}/remediation/${encodeURIComponent(stageAttemptId)}`,
    {},
    accessToken
  );
}

export async function completeRemediation(
  accessToken: string,
  sessionId: string,
  stageAttemptId: string,
  clientEventId: string
): Promise<void> {
  await requestJson(
    `/api/v1/learning/sessions/${encodeURIComponent(
      sessionId
    )}/remediation/${encodeURIComponent(stageAttemptId)}/complete`,
    {
      method: "POST",
      body: JSON.stringify({ client_event_id: clientEventId })
    },
    accessToken
  );
}

export async function loadTeacherCourses(
  accessToken: string
): Promise<TeacherCourse[]> {
  return requestJson<TeacherCourse[]>(
    "/api/v1/teacher/courses",
    {},
    accessToken
  );
}

export async function loadTeacherInbox(
  accessToken: string
): Promise<TeacherInboxItem[]> {
  return requestJson<TeacherInboxItem[]>(
    "/api/v1/teacher/inbox",
    {},
    accessToken
  );
}

export async function loadTeacherCohortStats(
  accessToken: string,
  courseId: string
): Promise<TeacherCohortStats> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<TeacherCohortStats>(
    `/api/v1/teacher/cohort-stats?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadPendingMasteryInheritanceReviews(
  accessToken: string,
  courseId: string
): Promise<MasteryInheritanceReview[]> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<MasteryInheritanceReview[]>(
    `/api/v1/teacher/mastery-inheritance-reviews?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadQuestionGradingReviews(
  accessToken: string,
  courseId: string,
  cursor?: string
): Promise<QuestionGradingReviewPage> {
  const query = new URLSearchParams({
    course_id: courseId,
    limit: "25"
  });
  if (cursor) query.set("cursor", cursor);
  return requestJson<QuestionGradingReviewPage>(
    `/api/v1/teacher/question-grading-reviews?${query.toString()}`,
    {},
    accessToken
  );
}

export async function resolveQuestionGradingReview(
  accessToken: string,
  questionAttemptId: string,
  payload: QuestionGradingReviewResolve
): Promise<AttemptResult> {
  return requestJson<AttemptResult>(
    `/api/v1/teacher/question-grading-reviews/${encodeURIComponent(
      questionAttemptId
    )}/resolve`,
    {
      method: "POST",
      body: JSON.stringify({ ...payload, reason: payload.reason.trim() })
    },
    accessToken
  );
}

export async function loadMasteryInheritanceDispositionHistory(
  accessToken: string,
  courseId: string
): Promise<MasteryInheritanceReviewDispositionHistory[]> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<MasteryInheritanceReviewDispositionHistory[]>(
    `/api/v1/teacher/mastery-inheritance-disposition-history?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadMasteryInheritanceContentRevisionHandoffs(
  accessToken: string,
  courseId: string
): Promise<MasteryInheritanceContentRevisionHandoff[]> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<MasteryInheritanceContentRevisionHandoff[]>(
    `/api/v1/teacher/mastery-inheritance-content-revision-handoffs?${query.toString()}`,
    {},
    accessToken
  );
}

export async function loadMasteryInheritanceReviewDisposition(
  accessToken: string,
  reviewKey: string,
  courseId: string
): Promise<MasteryInheritanceReviewDisposition | null> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<MasteryInheritanceReviewDisposition | null>(
    `/api/v1/teacher/mastery-inheritance-reviews/${encodeURIComponent(
      reviewKey
    )}/dispositions?${query.toString()}`,
    {},
    accessToken
  );
}

export async function acknowledgeMasteryInheritanceReview(
  accessToken: string,
  reviewKey: string,
  courseId: string,
  note: string
): Promise<MasteryInheritanceReviewAcknowledgement> {
  return requestJson<MasteryInheritanceReviewAcknowledgement>(
    `/api/v1/teacher/mastery-inheritance-reviews/${encodeURIComponent(
      reviewKey
    )}/acknowledge`,
    {
      method: "POST",
      body: JSON.stringify({ course_id: courseId, note: note.trim() || null })
    },
    accessToken
  );
}

export async function appendMasteryInheritanceReviewDisposition(
  accessToken: string,
  reviewKey: string,
  payload: MasteryInheritanceReviewDispositionCreate
): Promise<MasteryInheritanceReviewDisposition> {
  return requestJson<MasteryInheritanceReviewDisposition>(
    `/api/v1/teacher/mastery-inheritance-reviews/${encodeURIComponent(
      reviewKey
    )}/dispositions`,
    {
      method: "POST",
      body: JSON.stringify({
        ...payload,
        note: payload.note?.trim() || null
      })
    },
    accessToken
  );
}

export async function loadTeacherStudentRecheckPlans(
  accessToken: string,
  courseId: string
): Promise<TeacherStudentRecheckPlan[]> {
  const query = new URLSearchParams({ course_id: courseId });
  return requestJson<TeacherStudentRecheckPlan[]>(
    `/api/v1/teacher/mastery-inheritance-rechecks?${query.toString()}`,
    {},
    accessToken
  );
}

export async function createMasteryInheritanceRecheckAssignments(
  accessToken: string,
  reviewKey: string,
  payload: MasteryInheritanceRecheckAssignmentCreate
): Promise<MasteryInheritanceRecheckAssignmentRun> {
  return requestJson<MasteryInheritanceRecheckAssignmentRun>(
    `/api/v1/teacher/mastery-inheritance-reviews/${encodeURIComponent(
      reviewKey
    )}/student-recheck-assignments`,
    { method: "POST", body: JSON.stringify(payload) },
    accessToken
  );
}

export async function loadStudentRecheckAssignments(
  accessToken: string,
  courseId?: string
): Promise<StudentRecheckAssignment[]> {
  const query = courseId
    ? `?${new URLSearchParams({ course_id: courseId }).toString()}`
    : "";
  return requestJson<StudentRecheckAssignment[]>(
    `/api/v1/learning/recheck-assignments${query}`,
    {},
    accessToken
  );
}
import { captureSessionRequest, expireSessionRequest } from "./authSession";

export type SchoolBankMode = "foundation" | "writing" | "problem";
export interface SchoolBankQuestion {
  id: string; original_id: string; kind: "choice" | "written" | "problem";
  chapter_order: number; chapter: string; topic_ids: string[]; standardized_type: string;
  prompt: { text: string; parts: string[]; tables: { caption: string; headers: string[]; rows: string[][] }[] };
  options: { id: string; label: string; feedback: string }[];
  answer: string; explanation: string; steps: string[]; grading_mode: "objective" | "self_check";
  sources: { source_id: string; locator: string }[];
  reviews: { path: string; hash: string }[];
}
export interface SchoolBankCatalog {
  bank_id: string; bank_sha256: string; algorithm_version: string; course_id: string;
  question_count: number; counts: Record<SchoolBankMode, number>; legacy_excluded_count: number;
  formal_grading: false;
  sources: { id: string; filename: string; sha256: string }[];
  chapters: { chapter_order: number; chapter: string; counts: Record<SchoolBankMode, number> }[];
  topics: { id: string; title: string; path: string; counts: Record<SchoolBankMode, number> }[];
}
export interface SchoolBankSelection {
  bank_id: string; bank_sha256: string; algorithm_version: string; mode: SchoolBankMode;
  random_seed: number; available: number; questions: SchoolBankQuestion[]; formal_grading: false;
}
export function loadSchoolBank(courseId: string, token: string): Promise<SchoolBankCatalog> {
  return requestJson(`/api/v1/learning/school-final-bank?${new URLSearchParams({course_id: courseId})}`, {}, token);
}
export function selectSchoolBank(payload: {
  course_id: string; mode: SchoolBankMode; question_count: number; random_seed: number;
  chapter_order?: number | null; topic_ids?: string[]; exclude_ids?: string[];
}, token: string): Promise<SchoolBankSelection> {
  return requestJson('/api/v1/learning/school-final-bank/select', {method:'POST',body:JSON.stringify(payload)}, token);
}

export interface SchoolPracticeScope {
  course_id: string; topic_id: string; practice_mode: 'default' | 'scope' | 'independent' | 'variant';
}
export interface SchoolPracticeAnswer { answer: string; checked: boolean }
export interface SchoolPracticeSnapshot {
  selection: Parameters<typeof selectSchoolBank>[0] | null;
  question_ids: string[]; responses: Record<string, SchoolPracticeAnswer>;
}
export interface SchoolPracticeProgress extends SchoolPracticeScope {
  user_id: string; bank_sha256: string; revision: number; saved_at: string | null;
  snapshot: SchoolPracticeSnapshot | null; formal_grading: false;
}
export function loadSchoolProgress(scope: SchoolPracticeScope, token: string): Promise<SchoolPracticeProgress> {
  return requestJson(`/api/v1/learning/school-final-bank/progress?${new URLSearchParams({...scope})}`, {}, token);
}
export function saveSchoolProgress(payload: SchoolPracticeScope & {
  bank_sha256: string; expected_revision: number; snapshot: SchoolPracticeSnapshot;
}, token: string): Promise<SchoolPracticeProgress> {
  return requestJson('/api/v1/learning/school-final-bank/progress', {method:'PUT',body:JSON.stringify(payload)}, token);
}

export interface SchoolTopicProgress {
  course_id: string; topic_id: string; user_id: string; bank_sha256: string;
  revision: number; completed: boolean; saved_at: string | null;
}
export function loadSchoolTopicProgress(courseId: string, topicId: string, token: string): Promise<SchoolTopicProgress> {
  const query = new URLSearchParams({ course_id: courseId, topic_id: topicId });
  return requestJson(`/api/v1/learning/school-final-bank/topic-progress?${query}`, {}, token);
}
export function saveSchoolTopicProgress(payload: {
  course_id: string; topic_id: string; bank_sha256: string; expected_revision: number; completed: boolean;
}, token: string): Promise<SchoolTopicProgress> {
  return requestJson('/api/v1/learning/school-final-bank/topic-progress',
    { method: 'PUT', body: JSON.stringify(payload) }, token);
}
