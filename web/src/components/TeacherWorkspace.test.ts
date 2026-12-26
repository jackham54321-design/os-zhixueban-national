import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  acknowledgeMasteryInheritanceReview: vi.fn(),
  appendMasteryInheritanceReviewDisposition: vi.fn(),
  createMasteryInheritanceRecheckAssignments: vi.fn(),
  loadMasteryInheritanceContentRevisionHandoffs: vi.fn(),
  loadMasteryInheritanceDispositionHistory: vi.fn(),
  loadMasteryInheritanceReviewDisposition: vi.fn(),
  loadPendingMasteryInheritanceReviews: vi.fn(),
  loadQuestionGradingReviews: vi.fn(),
  resolveQuestionGradingReview: vi.fn(),
  loadTeacherCourses: vi.fn(),
  loadTeacherInbox: vi.fn(),
  loadTeacherCohortStats: vi.fn(),
  loadTeacherStudentRecheckPlans: vi.fn()
}));

vi.mock("../api", () => ({
  ApiError: class ApiError extends Error {},
  ...api
}));

import TeacherWorkspace from "./TeacherWorkspace.vue";
import { ApiError } from "../api";

const course = {
  course_id: "course-1",
  course_code: "OS-101",
  course_title: "操作系统",
  current_content_version_label: "v1.9",
  pending_mastery_inheritance_reviews: 1
};

const secondCourse = {
  course_id: "course-2",
  course_code: "OS-201",
  course_title: "操作系统",
  current_content_version_label: "v2.0",
  pending_mastery_inheritance_reviews: 0
};

function deferred<T>(): {
  promise: Promise<T>;
  resolve: (value: T) => void;
} {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((resolvePromise) => {
    resolve = resolvePromise;
  });
  return { promise, resolve };
}

const difference = {
  review_key: "difference-1",
  course_id: "course-1",
  source_content_version_id: "version-1",
  source_content_version_label: "v1.0",
  target_content_version_id: "version-2",
  target_content_version_label: "v2.0",
  source_knowledge_point_source_id: "KP-01",
  target_knowledge_point_source_id: "KP-01",
  target_knowledge_point_name: "进程状态",
  reason_code: "mapping_requires_review",
  rule_version: "mastery-inheritance-v1",
  affected_learner_count: 3
};

describe("TeacherWorkspace", () => {
  it("keeps service failures distinct from missing course authorization", async () => {
    api.loadTeacherCourses.mockRejectedValue(Object.assign(new ApiError(503, "temporary_unavailable", {}), { status: 503, code: "temporary_unavailable" }));
    const wrapper = mount(TeacherWorkspace, { props: { accessToken: "local-test" } });
    await flushPromises();
    expect(wrapper.get('[role="alert"]').text()).toContain("刷新重试");
    expect(wrapper.text()).not.toContain("当前令牌没有教师课程授权");
  });
  beforeEach(() => {
    vi.resetAllMocks();
    api.loadTeacherCourses.mockResolvedValue([course]);
    api.loadTeacherInbox.mockResolvedValue([]);
    api.loadTeacherCohortStats.mockResolvedValue({
      course_id: course.course_id,
      total_active_enrollments: 0,
      cohorts: []
    });
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([difference]);
    api.loadQuestionGradingReviews.mockResolvedValue({
      items: [],
      next_cursor: null
    });
    api.resolveQuestionGradingReview.mockResolvedValue({
      id: "attempt-1",
      question_source_id: "Q-0001",
      correct: true,
      score: 0.8,
      review_status: "teacher_approved"
    });
    api.loadMasteryInheritanceContentRevisionHandoffs.mockResolvedValue([]);
    api.loadMasteryInheritanceDispositionHistory.mockResolvedValue([]);
    api.loadMasteryInheritanceReviewDisposition.mockResolvedValue({
      id: "current-disposition-1",
      review_key: difference.review_key,
      course_id: course.course_id,
      action: "student_recheck",
      note: null,
      supersedes_disposition_id: null,
      decided_at: "2026-08-16T00:00:00Z"
    });
    api.acknowledgeMasteryInheritanceReview.mockResolvedValue({
      review_key: difference.review_key,
      status: "acknowledged",
      reviewed_at: "2026-08-16T00:00:00Z"
    });
    api.appendMasteryInheritanceReviewDisposition.mockResolvedValue({
      id: "disposition-1",
      review_key: difference.review_key,
      course_id: course.course_id,
      action: "student_recheck",
      note: null,
      supersedes_disposition_id: null,
      decided_at: "2026-08-16T00:00:00Z"
    });
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([
      {
        review_key: difference.review_key,
        disposition_id: "disposition-1",
        source_content_version_label: "v1.0",
        target_content_version_label: "v2.0",
        target_knowledge_point_name: "进程状态",
        reason_code: "mapping_requires_review",
        eligible_learner_count: 3,
        assigned_learner_count: 0,
        completed_learner_count: 0,
        cancelled_learner_count: 0,
        due_at: null,
        status: "ready_to_assign"
      }
    ]);
    api.createMasteryInheritanceRecheckAssignments.mockResolvedValue({
      id: "assignment-run-1",
      review_key: difference.review_key,
      disposition_id: "disposition-1",
      course_id: course.course_id,
      target_content_version_id: "version-2",
      target_knowledge_point_source_id: "KP-01",
      stage_source_id: "STG-01-1",
      due_at: "2026-08-23T04:00:00Z",
      status: "assigned",
      eligible_learner_count: 3,
      assigned_learner_count: 3,
      created_at: "2026-08-16T00:00:00Z"
    });
  });

  it("drops previously displayed course data when a refresh explicitly denies access",async()=>{
    const w = mount(TeacherWorkspace,{props:{accessToken:"teacher-token"}});
    await flushPromises();
    expect(w.find(".teacher-course-tabs").exists()).toBe(true);
    api.loadTeacherCourses.mockRejectedValueOnce(Object.assign(new ApiError(403,"role_scope_required",{}),{status:403}));
    await w.get(".workspace-heading button").trigger("click");await flushPromises();
    expect(w.get("[role=alert]").text()).toContain("没有这门课程的教师权限");
    expect(w.find(".teacher-course-tabs, [data-teacher-inbox], [data-cohort-stats], [data-question-grading-reviews], [data-ui-key=teacher-content-feedback]").exists()).toBe(false);
    expect(w.text()).not.toContain("当前课程没有待复核事项");
    await w.get(".workspace-heading button").trigger("click");await flushPromises();
    expect(w.find(".teacher-course-tabs").exists()).toBe(true);
    w.unmount();
  });

  it("shows aggregate-only disposition history without inferring learner facts", async () => {
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([]);
    api.loadMasteryInheritanceDispositionHistory.mockResolvedValue([
      {
        review_key: difference.review_key,
        source_content_version_label: "v1.0",
        target_content_version_label: "v2.0",
        target_knowledge_point_name: "进程状态",
        reason_code: "mapping_requires_review",
        dispositions: [
          {
            action: "student_recheck",
            note: null,
            status: "superseded",
            decided_at: "2026-08-16T00:00:00Z",
            recheck_assignment: {
              due_at: "2026-08-23T04:00:00Z",
              eligible_learner_count: 3,
              assigned_learner_count: 3,
              completed_learner_count: 1,
              cancelled_learner_count: 2,
              cancellation_reason_codes: ["disposition_superseded"]
            }
          },
          {
            action: "content_revision",
            note: "改由内容修订处理。",
            status: "current",
            decided_at: "2026-08-16T01:00:00Z",
            recheck_assignment: null
          }
        ]
      }
    ]);
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.text()).toContain("版本差异处置历史");
    expect(wrapper.text()).toContain("已被替代");
    expect(wrapper.text()).toContain("当前有效");
    expect(wrapper.text()).toContain("已完成 1 项，已取消 2 项");
    expect(wrapper.text()).toContain("后续处置已替代");
    expect(wrapper.text()).toContain("不展示学生个人作答或掌握度");
  });

  it("shows a current content-revision handoff without pretending content changed", async () => {
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([]);
    api.loadMasteryInheritanceContentRevisionHandoffs.mockResolvedValue([
      {
        review_key: difference.review_key,
        course_id: course.course_id,
        source_content_version_id: "version-1",
        source_content_version_label: "v1.0",
        revision_base_content_version_id: "version-2",
        revision_base_content_version_label: "v2.0",
        source_knowledge_point_source_id: "KP-01",
        target_knowledge_point_source_id: "KP-01",
        target_knowledge_point_name: "进程状态",
        reason_code: "mapping_requires_review",
        rule_version: "mastery-inheritance-v1",
        note: "定义需按新课程范围重写。",
        decided_at: "2026-08-16T01:00:00Z",
        status: "ready_for_source_package"
      }
    ]);
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.text()).toContain("内容修订交接");
    expect(wrapper.text()).toContain("修订基线：v2.0");
    expect(wrapper.text()).toContain("可据此准备下一份内容包");
    expect(wrapper.text()).toContain("不代表内容已发布");
    expect(wrapper.findAll("[data-content-revision-handoff]")).toHaveLength(1);
    expect(api.loadMasteryInheritanceContentRevisionHandoffs).toHaveBeenCalledWith(
      "teacher-token",
      "course-1"
    );
  });

  it("shows class counts without student names", async () => {
    api.loadTeacherCohortStats.mockResolvedValue({
      course_id: course.course_id,
      total_active_enrollments: 3,
      cohorts: [
        { cohort_code: "pilot-01", enrolled_count: 2 },
        { cohort_code: null, enrolled_count: 1 }
      ]
    });
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.text()).toContain("班级人数");
    expect(wrapper.text()).toContain("只显示各班人数，不列出学生名单");
    expect(wrapper.text()).toContain("pilot-01");
    expect(wrapper.text()).toContain("未分班");
    expect(wrapper.text()).toContain("2 人");
    expect(wrapper.text()).not.toContain("同班学生");
    expect(api.loadTeacherCohortStats).toHaveBeenCalledWith(
      "teacher-token",
      "course-1"
    );
  });

  it("refreshes the current disposition before explicitly correcting it", async () => {
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([]);
    api.loadMasteryInheritanceDispositionHistory.mockResolvedValue([
      {
        review_key: difference.review_key,
        source_content_version_label: "v1.0",
        target_content_version_label: "v2.0",
        target_knowledge_point_name: "进程状态",
        reason_code: "mapping_requires_review",
        dispositions: [
          {
            action: "student_recheck",
            note: null,
            status: "superseded",
            decided_at: "2026-08-16T00:00:00Z",
            recheck_assignment: null
          },
          {
            action: "content_revision",
            note: "当前计划。",
            status: "current",
            decided_at: "2026-08-16T01:00:00Z",
            recheck_assignment: null
          }
        ]
      }
    ]);
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.findAll("[data-action='correct-inheritance-disposition']")).toHaveLength(1);
    await wrapper
      .get("select[data-correction-review-key='difference-1']")
      .setValue("none");
    await wrapper
      .get("textarea[data-correction-note='difference-1']")
      .setValue("无需继续安排。");
    await wrapper
      .get("button[data-action='correct-inheritance-disposition']")
      .trigger("click");
    await flushPromises();

    expect(api.loadMasteryInheritanceReviewDisposition).toHaveBeenCalledWith(
      "teacher-token",
      "difference-1",
      "course-1"
    );
    expect(api.appendMasteryInheritanceReviewDisposition).toHaveBeenCalledWith(
      "teacher-token",
      "difference-1",
      expect.objectContaining({
        course_id: "course-1",
        action: "none",
        note: "无需继续安排。",
        supersedes_disposition_id: "current-disposition-1"
      })
    );
  });

  it("lets a course-scoped teacher acknowledge a difference and append only a planned follow-up", async () => {
    const futureDueLocal = (() => {
      const d = new Date(Date.now() + 24 * 60 * 60 * 1000);
      const pad = (n: number) => String(n).padStart(2, "0");
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    })();
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.text()).toContain("版本差异处理");
    expect(wrapper.text()).toContain("进程状态");
    expect(wrapper.text()).toContain("影响 3 名学生");
    expect(wrapper.text()).toContain("不会自动改动学生记录");

    await wrapper.get("select[data-review-key='difference-1']").setValue("student_recheck");
    await wrapper.get("button[data-action='resolve-inheritance-review']").trigger("click");
    await flushPromises();

    expect(api.acknowledgeMasteryInheritanceReview).toHaveBeenCalledWith(
      "teacher-token",
      "difference-1",
      "course-1",
      ""
    );
    expect(api.appendMasteryInheritanceReviewDisposition).toHaveBeenCalledWith(
      "teacher-token",
      "difference-1",
      expect.objectContaining({
        course_id: "course-1",
        action: "student_recheck",
        supersedes_disposition_id: null
      })
    );

    expect(wrapper.text()).toContain("待分配学生复核");
    expect(wrapper.text()).toContain("符合条件 3 名学生");
    await wrapper
      .get("input[data-recheck-plan='disposition-1']")
      .setValue(futureDueLocal);
    await wrapper
      .get("button[data-action='create-student-recheck-assignments']")
      .trigger("click");
    await flushPromises();
    expect(api.createMasteryInheritanceRecheckAssignments).toHaveBeenCalledWith(
      "teacher-token",
      difference.review_key,
      expect.objectContaining({
        course_id: "course-1",
        disposition_id: "disposition-1",
        due_at: new Date(futureDueLocal).toISOString()
      })
    );
  });

  it("labels same-title courses and clears old course facts while the next course loads", async () => {
    const secondCourseDifferences = deferred<unknown[]>();
    const firstCourseDifference = {
      ...difference,
      review_key: "difference-course-1",
      course_id: course.course_id,
      source_content_version_label: course.current_content_version_label,
      target_content_version_label: "v1.9",
      target_knowledge_point_name: "第一门课程掌握度差异"
    };
    const secondCourseDifference = {
      ...firstCourseDifference,
      review_key: "difference-course-2",
      course_id: secondCourse.course_id,
      source_content_version_label: "v1.9",
      target_content_version_label: secondCourse.current_content_version_label,
      target_knowledge_point_name: "第二门课程掌握度差异"
    };
    api.loadTeacherCourses.mockResolvedValue([course, secondCourse]);
    api.loadTeacherCohortStats.mockImplementation(
      (_accessToken: string, courseId: string) =>
        Promise.resolve(
          courseId === secondCourse.course_id
            ? {
                course_id: secondCourse.course_id,
                total_active_enrollments: 1,
                cohorts: [{ cohort_code: "os-201", enrolled_count: 1 }]
              }
            : {
                course_id: course.course_id,
                total_active_enrollments: 2,
                cohorts: [{ cohort_code: "pilot-01", enrolled_count: 2 }]
              }
        )
    );
    api.loadPendingMasteryInheritanceReviews.mockImplementation(
      (_accessToken: string, courseId: string) =>
        courseId === secondCourse.course_id
          ? secondCourseDifferences.promise
          : Promise.resolve([firstCourseDifference])
    );
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([]);

    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.text()).toContain("OS-101");
    expect(wrapper.text()).toContain("v1.9");
    expect(wrapper.text()).toContain("第一门课程掌握度差异");

    await wrapper.findAll(".teacher-course-tabs button")[1].trigger("click");

    expect(wrapper.text()).toContain("OS-201");
    expect(wrapper.text()).toContain("v2.0");
    expect(wrapper.text()).not.toContain("第一门课程掌握度差异");
    expect(wrapper.text()).not.toContain("pilot-01");

    secondCourseDifferences.resolve([secondCourseDifference]);
    await flushPromises();

    expect(wrapper.text()).toContain("第二门课程掌握度差异");
    expect(wrapper.text()).not.toContain("第一门课程掌握度差异");
  });

  it("opens the matching course from the cross-course inbox", async () => {
    api.loadTeacherCourses.mockResolvedValue([course, secondCourse]);
    api.loadTeacherInbox.mockResolvedValue([
      {
        course_id: course.course_id,
        course_code: course.course_code,
        course_title: course.course_title,
        current_content_version_label: course.current_content_version_label,
        kind: "mastery_inheritance_review",
        pending_count: 1
      },
      {
        course_id: secondCourse.course_id,
        course_code: secondCourse.course_code,
        course_title: secondCourse.course_title,
        current_content_version_label: secondCourse.current_content_version_label,
        kind: "mastery_inheritance_review",
        pending_count: 2
      }
    ]);
    const secondCourseDifference = {
      ...difference,
      review_key: "difference-course-2",
      course_id: secondCourse.course_id,
      source_content_version_label: "v1.9",
      target_content_version_label: secondCourse.current_content_version_label,
      target_knowledge_point_name: "第二门课程掌握度差异"
    };
    api.loadPendingMasteryInheritanceReviews.mockImplementation(
      (_accessToken: string, courseId: string) =>
        Promise.resolve(
          courseId === course.course_id ? [difference] : [secondCourseDifference]
        )
    );
    api.loadTeacherStudentRecheckPlans.mockResolvedValue([]);

    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.get("[data-teacher-inbox]").text()).toContain("跨课程待办");
    expect(wrapper.text()).toContain("待确认掌握度差异");
    expect(wrapper.text()).not.toContain("待下发学生复核");

    await wrapper.get('[data-inbox-course="course-2"]').trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("第二门课程掌握度差异");
    expect(wrapper.text()).not.toContain("进程状态");
  });

  it("labels ready recheck and content-revision inbox items", async () => {
    api.loadTeacherCourses.mockResolvedValue([course]);
    api.loadTeacherInbox.mockResolvedValue([
      {
        course_id: course.course_id,
        course_code: course.course_code,
        course_title: course.course_title,
        current_content_version_label: course.current_content_version_label,
        kind: "student_recheck_assignment",
        pending_count: 1
      },
      {
        course_id: course.course_id,
        course_code: course.course_code,
        course_title: course.course_title,
        current_content_version_label: course.current_content_version_label,
        kind: "content_revision_handoff",
        pending_count: 2
      }
    ]);

    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "token" }
    });
    await flushPromises();

    expect(wrapper.get("[data-teacher-inbox]").text()).toContain("待下发学生复核");
    expect(wrapper.get("[data-teacher-inbox]").text()).toContain("待准备内容修订");
  });

  it("shows pending grading facts and confirms the stored provisional score", async () => {
    const gradingReview = {
      question_attempt_id: "attempt-1",
      course_id: course.course_id,
      stage_attempt_id: "stage-attempt-1",
      content_version_id: "version-1",
      stage_source_id: "STG-01-1",
      question_source_id: "Q-0001",
      prompt: "说明进程与程序的区别。",
      response: "进程是动态执行。",
      rubric_points: { dynamic_execution: 6, state: 4 },
      provisional_score: 0.8,
      feedback_codes: ["needs_teacher"],
      scoring_version: "rubric-grading-v1"
    };
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadQuestionGradingReviews.mockResolvedValue({
      items: [gradingReview],
      next_cursor: null
    });
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();

    expect(wrapper.get("[data-question-grading-reviews]").text()).toContain(
      "说明进程与程序的区别。"
    );
    expect(wrapper.text()).toContain("模型暂存分：0.8");
    await wrapper
      .get("textarea[data-grading-reason='attempt-1']")
      .setValue("量规得分点均已满足。 ");
    await wrapper
      .get("button[data-action='approve-question-grading-review']")
      .trigger("click");
    await flushPromises();

    expect(api.resolveQuestionGradingReview).toHaveBeenCalledWith(
      "teacher-token",
      "attempt-1",
      expect.objectContaining({
        decision: "approve_score",
        final_score: 0.8,
        reason: "量规得分点均已满足。"
      })
    );
  });

  it("requires a bounded explicit override score and keeps the retry request id stable", async () => {
    const gradingReview = {
      question_attempt_id: "attempt-retry",
      course_id: course.course_id,
      stage_attempt_id: "stage-attempt-1",
      content_version_id: "version-1",
      stage_source_id: "STG-01-1",
      question_source_id: "Q-0001",
      prompt: "说明进程与程序的区别。",
      response: "进程是动态执行。",
      rubric_points: { dynamic_execution: 6 },
      provisional_score: 0.8,
      feedback_codes: [],
      scoring_version: "rubric-grading-v1"
    };
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadQuestionGradingReviews.mockResolvedValue({
      items: [gradingReview],
      next_cursor: null
    });
    api.resolveQuestionGradingReview.mockRejectedValueOnce(new Error("temporary"));
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();
    await wrapper
      .get("textarea[data-grading-reason='attempt-retry']")
      .setValue("第二得分点不完整。");
    await wrapper.get("input[data-grading-score='attempt-retry']").setValue("1.2");
    await wrapper
      .get("button[data-action='override-question-grading-review']")
      .trigger("click");
    await flushPromises();
    expect(api.resolveQuestionGradingReview).not.toHaveBeenCalled();

    await wrapper.get("input[data-grading-score='attempt-retry']").setValue("0.6");
    await wrapper
      .get("button[data-action='override-question-grading-review']")
      .trigger("click");
    await flushPromises();
    await wrapper
      .get("button[data-action='override-question-grading-review']")
      .trigger("click");
    await flushPromises();
    const firstPayload = api.resolveQuestionGradingReview.mock.calls[0][2];
    const secondPayload = api.resolveQuestionGradingReview.mock.calls[1][2];
    expect(firstPayload.request_id).toBe(secondPayload.request_id);
    expect(secondPayload).toMatchObject({
      decision: "override_score",
      final_score: 0.6,
      reason: "第二得分点不完整。"
    });
  });

  it("rejects a blank override score before JavaScript can coerce it to zero", async () => {
    const gradingReview = {
      question_attempt_id: "attempt-blank-score",
      course_id: course.course_id,
      stage_attempt_id: "stage-attempt-1",
      content_version_id: "version-1",
      stage_source_id: "STG-01-1",
      question_source_id: "Q-0001",
      prompt: "说明进程与程序的区别。",
      response: "进程是动态执行。",
      rubric_points: { dynamic_execution: 6 },
      provisional_score: 0.8,
      feedback_codes: [],
      scoring_version: "rubric-grading-v1"
    };
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadQuestionGradingReviews.mockResolvedValue({
      items: [gradingReview],
      next_cursor: null
    });
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();
    await wrapper
      .get("textarea[data-grading-reason='attempt-blank-score']")
      .setValue("第二得分点不完整。");
    await wrapper
      .get("button[data-action='override-question-grading-review']")
      .trigger("click");
    await flushPromises();

    expect(api.resolveQuestionGradingReview).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("请填写 0 到 1 之间的改分。");
  });

  it("loads one bounded next grading page and appends without duplicates", async () => {
    const first = {
      question_attempt_id: "attempt-page-1",
      course_id: course.course_id,
      stage_attempt_id: "stage-attempt-1",
      content_version_id: "version-1",
      stage_source_id: "STG-01-1",
      question_source_id: "Q-0001",
      prompt: "第一页题目",
      response: "答案一",
      rubric_points: { point: 1 },
      provisional_score: 0.8,
      feedback_codes: [],
      scoring_version: "rubric-grading-v1"
    };
    const second = { ...first, question_attempt_id: "attempt-page-2", prompt: "第二页题目" };
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadQuestionGradingReviews
      .mockResolvedValueOnce({ items: [first], next_cursor: "cursor-page-1" })
      .mockResolvedValueOnce({ items: [first, second], next_cursor: null });
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();
    expect(wrapper.text()).toContain("第一页题目");
    await wrapper
      .get("button[data-action='load-more-question-grading-reviews']")
      .trigger("click");
    await flushPromises();

    expect(api.loadQuestionGradingReviews).toHaveBeenLastCalledWith(
      "teacher-token",
      "course-1",
      "cursor-page-1"
    );
    expect(wrapper.text()).toContain("第二页题目");
    expect(wrapper.findAll("[data-question-grading-review]")).toHaveLength(2);
    expect(
      wrapper.find("button[data-action='load-more-question-grading-reviews']").exists()
    ).toBe(false);
  });

  it("keeps the same grading request id when the post-resolution refresh fails", async () => {
    const gradingReview = {
      question_attempt_id: "attempt-refresh-retry",
      course_id: course.course_id,
      stage_attempt_id: "stage-attempt-1",
      content_version_id: "version-1",
      stage_source_id: "STG-01-1",
      question_source_id: "Q-0001",
      prompt: "刷新失败重试题目",
      response: "进程是动态执行。",
      rubric_points: { dynamic_execution: 6 },
      provisional_score: 0.8,
      feedback_codes: [],
      scoring_version: "rubric-grading-v1"
    };
    api.loadPendingMasteryInheritanceReviews.mockResolvedValue([]);
    api.loadQuestionGradingReviews.mockResolvedValue({
      items: [gradingReview],
      next_cursor: null
    });
    const wrapper = mount(TeacherWorkspace, {
      props: { accessToken: "teacher-token" }
    });
    await flushPromises();
    await wrapper
      .get("textarea[data-grading-reason='attempt-refresh-retry']")
      .setValue("量规得分点均已满足。");
    api.loadTeacherCourses.mockRejectedValueOnce(new Error("refresh failed"));
    await wrapper
      .get("button[data-action='approve-question-grading-review']")
      .trigger("click");
    await flushPromises();
    await wrapper
      .get("button[data-action='approve-question-grading-review']")
      .trigger("click");
    await flushPromises();

    const firstPayload = api.resolveQuestionGradingReview.mock.calls[0][2];
    const secondPayload = api.resolveQuestionGradingReview.mock.calls[1][2];
    expect(firstPayload.request_id).toBe(secondPayload.request_id);
  });
});
