import type {
  KnowledgePointNavigation,
  LearningOverview,
  LearningPosition,
  LearningPositionUpdate,
  LearningStageOverview,
  StageRoadmap
} from "../api";

export const stageFixture: LearningStageOverview = {
  source_id: "STG-01-1",
  stage_order: 1,
  chapter_order: 1,
  chapter: "进程管理",
  difficulty_level: "基础",
  objective: "掌握进程管理基础",
  question_count: 1,
  retest_opportunities: 2,
  attempts_used: 0,
  latest_passed: null,
  retests_remaining: 2
};

export const courseFixture: LearningOverview = {
  course_id: "course-1",
  course_code: "OS-TEST",
  course_title: "操作系统",
  content_version_id: "content-version-1",
  content_version_label: "test-v1",
  access_mode: "published",
  available_paths: ["beginner"],
  selected_learning_goal: "beginner",
  continue_target: null,
  chapters: [
    {
      chapter_order: 1,
      chapter: "进程管理",
      stage_source_ids: ["STG-01-1"],
      knowledge_point_count: 2
    }
  ],
  stages: [stageFixture]
};

export const stageRoadmapFixture: StageRoadmap = {
  course_id: "course-1",
  content_version_id: "content-version-1",
  stage: stageFixture,
  algorithm_version: "roadmap-v1",
  ordered_source_ids: ["KP-01-001", "KP-01-002"],
  segments: [
    {
      key: "进程基础",
      title: "进程基础",
      points: [
        {
          source_id: "KP-01-001",
          name: "进程的定义",
          learning_unit: "进程基础",
          position: 1,
          learning_state: "not_started"
        },
        {
          source_id: "KP-01-002",
          name: "进程的特征",
          learning_unit: "进程基础",
          position: 2,
          learning_state: "not_started"
        }
      ]
    }
  ],
  edges: [
    {
      source_id: "recommended:KP-01-001:KP-01-002",
      from_source_id: "KP-01-001",
      to_source_id: "KP-01-002",
      kind: "recommended"
    }
  ],
  previous_stage: null,
  next_stage: null
};

export const knowledgePointFixture: KnowledgePointNavigation = {
  course_id: "course-1",
  content_version_id: "content-version-1",
  content_version_label: "v1.9",
  access_mode: "public",
  stage_source_id: "STG-01-1",
  source_id: "KP-01-001",
  name: "进程的定义",
  aliases: [],
  chapter: "进程管理",
  learning_unit: "进程基础",
  position: 1,
  source_reference: "KP-01-001",
  learning_objective: null,
  mastery_requirement: null,
  teaching_scope: null,
  beginner_explanation: null,
  reinforcement_explanation: null,
  exam_extension: null,
  teaching_blocks: [],
  past_exam_questions: [],
  review_practice_questions: [],
  learning_order: {
    required_predecessors: [],
    recommended_predecessor: null
  },
  confusable_points: [],
  previous_point: null,
  previous_lesson: null,
  next_point: {
    source_id: "KP-01-002",
    name: "进程的特征"
  },
  next_lesson: null
};

export const positionPayload: LearningPositionUpdate = {
  course_id: "course-1",
  content_version_id: "content-version-1",
  path_type: "beginner",
  stage_source_id: "STG-01-1",
  knowledge_point_source_id: "KP-01-001",
  client_event_id: "position:event-1"
};

export const positionFixture: LearningPosition = {
  path_id: "path-1",
  event_id: "event-1",
  path_type: "beginner",
  stage_source_id: "STG-01-1",
  knowledge_point_source_id: "KP-01-001",
  target_url:
    "/learn/points/KP-01-001?courseId=course-1&stageId=STG-01-1",
  algorithm_version: "path-v1"
};

export function okJson(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" }
  });
}
