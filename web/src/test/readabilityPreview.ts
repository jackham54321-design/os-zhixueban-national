import {
  computed,
  createApp,
  defineComponent,
  h,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
  type Component
} from "vue";
import {
  RouterView,
  createRouter,
  createWebHashHistory,
  useRoute,
  type RouteRecordRaw
} from "vue-router";

import curriculum from "../../../scripts/beginner_full_path/data/curriculum.json";
import examModulePreview from "./preview-fixtures/exam408.json";
import type {
  Exam408,
  FinalReview,
  LearningOverview,
  LearningRecord as LearningRecordPayload,
  LearningReviewScheduleList,
  StudentRecheckAssignment
} from "../api";
import "../exam408Learning.css";
import "../style.css";
import "../systemFusion.css";
import BeginnerRoadmap from "../components/BeginnerRoadmap.vue";
import Exam408Workspace from "../components/Exam408Workspace.vue";
import FinalReviewWorkspace from "../components/FinalReviewWorkspace.vue";
import LearningHome from "../components/LearningHome.vue";
import LearningRecordView from "../components/LearningRecord.vue";
import { contrastReport } from "./contrastAudit";

const courseId = "readability-preview-course";
const versionId = "readability-preview-version";
const versionLabel = "2026 秋季课程版";
const lessonsByStage = new Map(
  curriculum.stages.map(stage => [
    stage.stage_id,
    curriculum.lessons.filter(lesson => lesson.stage_id === stage.stage_id)
  ])
);
const chapterByOrder = new Map(
  curriculum.chapters.map(chapter => [chapter.chapter_order, chapter])
);

const stages = curriculum.stages.map((stage, index) => {
  const chapter = chapterByOrder.get(stage.chapter_order)!;
  const lessons = lessonsByStage.get(stage.stage_id)!;
  return {
    source_id: stage.stage_id,
    stage_order: index + 1,
    chapter_order: stage.chapter_order,
    chapter: chapter.title,
    difficulty_level: "核心",
    objective: `学完 ${lessons.map(lesson => lesson.title).join("、")}，能完成概念辨析、迁移与期末题。`,
    question_count: stage.first_test_size,
    retest_opportunities: 2,
    attempts_used: 0,
    latest_passed: null,
    retests_remaining: 2
  };
});

const course: LearningOverview = {
  course_id: courseId,
  course_code: "READABILITY-LOCAL",
  course_title: "操作系统课程智能体",
  content_version_id: versionId,
  content_version_label: versionLabel,
  access_mode: "published",
  available_paths: ["beginner", "final_review", "exam_408"],
  selected_learning_goal: "beginner",
  continue_target: null,
  chapters: curriculum.chapters.map(chapter => ({
    chapter_order: chapter.chapter_order,
    chapter: chapter.title,
    stage_source_ids: curriculum.stages
      .filter(stage => stage.chapter_order === chapter.chapter_order)
      .map(stage => stage.stage_id),
    knowledge_point_count: chapter.lesson_anchor_ids.length
  })),
  stages
};

const reviews: LearningReviewScheduleList = {
  algorithm_version: "review-ladder-v1",
  items: [
    {
      course_id: courseId,
      course_title: course.course_title,
      content_version_label: versionLabel,
      content_version_is_current: true,
      knowledge_point_source_id: "KP-02-039",
      title: "程序与进程：从“菜谱”到“正在做菜”",
      due_at: "2026-10-06T10:00:00Z",
      interval_days: 3,
      target_url: `/learn/beginner?courseId=${courseId}`,
      unavailable_reason_code: null
    },
    {
      course_id: courseId,
      course_title: course.course_title,
      content_version_label: versionLabel,
      content_version_is_current: true,
      knowledge_point_source_id: "KP-05-027",
      title: "页面置换手算、缺页率与 Belady 异常",
      due_at: "2026-10-06T10:00:00Z",
      interval_days: 7,
      target_url: `/learn/beginner?courseId=${courseId}`,
      unavailable_reason_code: null
    },
    {
      course_id: courseId,
      course_title: course.course_title,
      content_version_label: "2026 春季课程版",
      content_version_is_current: false,
      knowledge_point_source_id: "KP-03-007",
      title: "FCFS、SJF 与 HRRN：排队规则怎样算",
      due_at: "2026-10-01T10:00:00Z",
      interval_days: 14,
      target_url: null,
      unavailable_reason_code: "target_version_not_current"
    }
  ]
};

const record: LearningRecordPayload = {
  course_id: courseId,
  course_title: course.course_title,
  content_version_id: versionId,
  content_version_label: versionLabel,
  summary: {
    stage_count: stages.length,
    passed_stage_count: 4,
    attempt_count: 6,
    final_diagnosis_attempt_count: 1,
    chapter_practice_attempt_count: 2,
    evidenced_knowledge_point_count: 12,
    open_wrong_question_count: 3
  },
  chapters: course.chapters.map(chapter => {
    const chapterOrder = chapter.chapter_order ?? 0;
    return {
      chapter_order: chapter.chapter_order,
      chapter: chapter.chapter,
      knowledge_point_count: chapter.knowledge_point_count,
      evidenced_knowledge_point_count: chapterOrder < 3 ? 4 : 0,
      average_mastery: chapterOrder < 3 ? 0.72 : null,
      attempt_count: chapterOrder < 3 ? 2 : 0,
      latest_score: chapterOrder < 3 ? 0.8 : null,
      weak_point_count: chapterOrder === 3 ? 2 : 0
    };
  }),
  stages: stages.map((stage, index) => ({
    ...stage,
    status: index < 4 ? "passed" : index === 4 ? "needs_remediation" : "not_started",
    completed_at: index < 4 ? "2026-10-01T10:00:00Z" : null,
    latest_score: index < 4 ? 0.8 : null
  })),
  weak_points: [
    {
      knowledge_point_source_id: "KP-05-027",
      knowledge_point_name: "页面置换手算、缺页率与 Belady 异常",
      chapter: "虚拟存储器",
      difficulty: "核心",
      open_wrong_question_count: 2,
      total_error_count: 3,
      mastery: 0.42,
      target_url: `/learn/beginner?courseId=${courseId}`,
      recommendation: "回看例题后再练一题。"
    }
  ],
  next_tasks: [
    {
      kind: "review_weak_point",
      title: "复习页面置换与缺页率",
      reason: "这部分仍有待巩固的错题。",
      target_url: `/learn/beginner?courseId=${courseId}`
    }
  ],
  algorithm_version: "learning-record-v3"
};

const finalReview: FinalReview = {
  course_id: courseId,
  course_title: course.course_title,
  content_version_id: versionId,
  content_version_label: versionLabel,
  diagnosis: { status: "needs_diagnosis", required_stage_count: 8, completed_stage_count: 2 },
  anchors: curriculum.chapters.map(chapter => ({
    stage_source_id: curriculum.stages.find(stage => stage.chapter_order === chapter.chapter_order)!.stage_id,
    stage_order: chapter.chapter_order,
    chapter: chapter.title,
    objective: lessonsByStage.get(curriculum.stages.find(stage => stage.chapter_order === chapter.chapter_order)!.stage_id)![0]!.title,
    status: chapter.chapter_order < 3 ? "passed" : "not_started",
    latest_score: chapter.chapter_order < 3 ? 0.8 : null
  })),
  practice_chapters: course.chapters.map(chapter => {
    const chapterOrder = chapter.chapter_order ?? 0;
    return {
    chapter_order: chapterOrder,
    chapter: chapter.chapter,
    available_question_count: 32,
    minimum_question_count: 20,
    review_band_counts: { foundation: 10, core: 12, challenge: 10 },
    available: true
    };
  }),
  actions: [
    {
      kind: "start_diagnosis",
      title: "开始全课程综合诊断",
      reason: "24 题覆盖八章，完成后按正式记录安排复习。",
      target_url: `/learn/final?courseId=${courseId}`,
      stage_source_id: "FINAL-REVIEW"
    }
  ],
  diagnostic_question_count: 24,
  estimated_minutes: 50,
  algorithm_version: "final-review-v3"
};

const exam: Exam408 = {
  course_id: courseId,
  course_title: course.course_title,
  content_version_id: versionId,
  course_path_binding_id: "preview-exam-binding",
  content_version_label: versionLabel,
  access_mode: "public",
  prompt_family: "exam-408-isolated-v1",
  algorithm_version: "exam-408-v1",
  ...(examModulePreview as Pick<Exam408, "stages" | "past_exam_index">)
};

const rechecks: StudentRecheckAssignment[] = [];

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" }
  });
}

function installSyntheticFetch(): void {
  globalThis.fetch = async input => {
    const target = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(target, window.location.origin);
    if (url.origin !== window.location.origin || !url.pathname.startsWith("/api/")) {
      return new Response(JSON.stringify({ detail: "preview_only" }), { status: 404 });
    }
    if (url.pathname.endsWith("/learning/overview")) return json([course]);
    if (url.pathname.endsWith("/learning/review-schedules")) return json(reviews);
    if (url.pathname.endsWith("/learning/student-recheck-assignments")) return json(rechecks);
    if (url.pathname.endsWith("/learning/record")) return json(record);
    if (url.pathname.endsWith("/learning/final-review")) return json(finalReview);
    if (url.pathname.endsWith("/learning/exam-408")) return json(exam);
    return new Response(JSON.stringify({ detail: "synthetic_route_not_implemented" }), { status: 404 });
  };
}

const routes: RouteRecordRaw[] = [
  { path: "/", redirect: `/learn?courseId=${courseId}` },
  { path: "/learn", component: LearningHome },
  { path: "/learn/beginner", component: BeginnerRoadmap },
  { path: "/learn/record", component: LearningRecordView },
  { path: "/learn/final", component: FinalReviewWorkspace },
  { path: "/learn/408", component: Exam408Workspace }
];

const router = createRouter({ history: createWebHashHistory(), routes });
const isFrame = new URLSearchParams(window.location.search).has("frame");
const options = [
  ["首页与复习卡", `/learn?courseId=${courseId}`],
  ["初学路线（21 个阶段 / 64 课）", `/learn/beginner?courseId=${courseId}`],
  ["学习档案", `/learn/record?courseId=${courseId}`],
  ["期末复习", `/learn/final?courseId=${courseId}`],
  ["408 课程目录（42 课）", `/learn/408?courseId=${courseId}`]
] as const;

const PreviewShell = defineComponent({
  setup() {
    const previewWidth = ref(new URLSearchParams(window.location.search).get("width") === "390" ? 390 : 1280);
    const initialRoute = window.location.hash.slice(1);
    const frameRoute = ref<string>(options.some(([, value]) => value === initialRoute) ? initialRoute : options[0][1]);
    const frameSource = computed(
      () => `${window.location.pathname}?frame=1#${frameRoute.value}`
    );
    return () => h("main", { class: "readability-preview" }, [
      h("header", { class: "readability-toolbar" }, [
        h("div", [
          h("strong", "本地组件可读性验收"),
          h("span", "合成数据 · 不连接账户或 API")
        ]),
        h("label", ["页面", h("select", {
          value: frameRoute.value,
          onChange: event => { frameRoute.value = (event.target as HTMLSelectElement).value; }
        }, options.map(([label, value]) => h("option", { value }, label)))]),
        h("div", { class: "readability-width" }, [
          h("button", { type: "button", onClick: () => { previewWidth.value = 390; } }, "窄 390"),
          h("button", { type: "button", onClick: () => { previewWidth.value = 1280; } }, "宽 1280")
        ])
      ]),
      h("section", {
        class: "readability-canvas",
        style: { width: `${previewWidth.value}px` },
        "data-preview-width": String(previewWidth.value)
      }, [
        h("iframe", {
          class: "readability-frame",
          src: frameSource.value,
          title: "课程组件布局验收",
          "data-preview-frame": "true"
        })
      ]),
      h("footer", { class: "readability-note" }, "课程数据来自 curriculum.json：64 个课名、21 个阶段目标。")
    ]);
  }
});

const frameTitle = (path: string): string => ({
  "/learn": "首页与复习卡",
  "/learn/beginner": "初学路线",
  "/learn/record": "学习档案",
  "/learn/final": "期末复习",
  "/learn/408": "408 课程目录"
})[path] ?? "组件预览";

const FrameShell = defineComponent({
  setup() {
    const route = useRoute();
    const metrics = ref({ scrollWidth: 0, clientWidth: 0 });
    const colors = ref("");
    const stageTwoLessons = curriculum.lessons
      .filter(lesson => lesson.stage_id === "STG-02-2")
      .map(lesson => lesson.title);
    const measure = async (): Promise<void> => {
      await nextTick();
      metrics.value = {
        scrollWidth: document.documentElement.scrollWidth,
        clientWidth: document.documentElement.clientWidth
      };
    };
    const refreshMeasure = () => { void measure(); };
    onMounted(() => {
      window.addEventListener("resize", refreshMeasure);
      void measure();
    });
    onBeforeUnmount(() => window.removeEventListener("resize", refreshMeasure));
    watch(() => route.fullPath, () => { void measure(); });
    return () => h("main", { class: "system-fusion readability-frame-page" }, [
      h(RouterView, {}, {
        default: ({ Component: current }: { Component: Component | undefined }) => current
          ? h(current, { accessToken: "local-readability-preview", refreshKey: 0, onStartTest: () => undefined })
          : null
      }),
      h("footer", { class: "readability-frame-measure", "data-preview-measurements": "true", "data-contrast-report": "true" }, [
        h("strong", frameTitle(route.path)),
        h("span", `宽度 ${metrics.value.clientWidth}px / 内容 ${metrics.value.scrollWidth}px`),
        h("button", { onClick: () => { colors.value = contrastReport(document.querySelector(".readability-frame-page")!); } }, "检查页面文字对比度"),
        h("pre", { style: "white-space:pre-wrap;overflow-wrap:anywhere" }, colors.value),
        h("details", [
          h("summary", "第 2 阶段课程名（9）"),
          h("ul", stageTwoLessons.map(title => h("li", title)))
        ])
      ])
    ]);
  }
});

installSyntheticFetch();
document.title = "课程可读性本地验收";
if (isFrame) {
  createApp(FrameShell).use(router).mount("#readability-preview");
} else {
  createApp(PreviewShell).mount("#readability-preview");
}
