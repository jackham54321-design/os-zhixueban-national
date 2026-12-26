import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "../api";
import TeacherFinalProgress from "./TeacherFinalProgress.vue";
import { freshLayoutKey } from "../uiPreferences";

vi.mock("../api", async (original) => {
  const actual = await original<typeof import("../api")>();
  return { ...actual, loadTeacherFinalProgress: vi.fn() };
});

const example: api.TeacherFinalProgress = {
  course_id: "course-a", registered_total: 3, visible_total: 2, offset: 0, limit: 20,
  cohort_code: "A", cohorts: ["A", "B"],
  topic_total: 38, question_total: 59, topics: [{ id: "paging", title: "分页" }],
  students: [
    { student_reference: "demo-1", student_number: "TEST0001", full_name: "示例甲",
      beginner: { total_stages: 3, practice_started_stages: 2, assessed_stages: 1, passed_stages: 1,
        has_saved_reading_position: true }, summary: {
      completed_topic_ids: ["paging"], topic_total: 38, answered_questions: 2,
      checked_questions: 1, has_topic_records: true, has_saved_practice: true,
      has_older_bank_records: false, has_unreadable_records: false, last_activity_at: null
    } },
    { student_reference: "demo-2", student_number: null, full_name: null,
      summary: { completed_topic_ids: [], topic_total: 38, answered_questions: 0,
        checked_questions: 0, has_topic_records: false, has_saved_practice: false,
        has_older_bank_records: false, has_unreadable_records: false, last_activity_at: null },
      beginner: null }
  ]
};

describe("TeacherFinalProgress", () => {
  beforeEach(() => vi.clearAllMocks());

  it("scopes fresh-layout search and expanded details to the selected class", async () => {
    vi.mocked(api.loadTeacherFinalProgress).mockResolvedValueOnce({
      ...example, students: [...example.students,{...example.students[0], full_name:"不可见姓名",summary:null}]
    }).mockResolvedValueOnce({
      ...example,cohort_code:"B",visible_total:1,students:[{...example.students[0],full_name:"示例乙",student_number:"TEST0003"}]
    });
    const wrapper = mount(TeacherFinalProgress,{
      props:{accessToken:"fixture",courseId:"course-a"},
      global:{provide:{[freshLayoutKey as symbol]:true}}
    });
    await flushPromises();
    expect(wrapper.findAll("details.student-card")).toHaveLength(2);
    expect(wrapper.text()).not.toContain("不可见姓名");
    expect(wrapper.get(".student-summary progress").attributes("max")).toBe("3");
    expect(wrapper.text()).toContain("暂无统计");
    await wrapper.get("input[type=search]").setValue("test0001");
    expect(wrapper.findAll("details.student-card")).toHaveLength(1);
    (wrapper.get("details.student-card").element as HTMLDetailsElement).open=true;
    await wrapper.get("select").setValue("B"); await flushPromises();
    expect(wrapper.text()).toContain("示例乙");
    expect(wrapper.text()).not.toContain("示例甲");
    expect(wrapper.get<HTMLInputElement>("input[type=search]").element.value).toBe("");
    expect((wrapper.get("details.student-card").element as HTMLDetailsElement).open).toBe(false);
    await wrapper.get("input[type=search]").setValue("示例甲");
    expect(wrapper.text()).toContain("本页没有匹配的学生");
    wrapper.unmount();
  });

  it("separates student marks, filled answers and reference checks", async () => {
    vi.mocked(api.loadTeacherFinalProgress).mockResolvedValue(example);
    const wrapper = mount(TeacherFinalProgress, { props: { accessToken: "teacher", courseId: "course-a" } });
    await flushPromises();
    expect(wrapper.text()).toContain("本班可查看进度 2 人");
    expect(wrapper.text()).toContain("示例甲");
    expect(wrapper.text()).toContain("1/38");
    expect(wrapper.text()).toContain("2/59 题");
    expect(wrapper.text()).toContain("1/59 题");
    expect(wrapper.text()).toContain("名册待匹配");
    expect(wrapper.text()).toContain("2/3 阶段");
    expect(wrapper.text()).toContain("1/3 阶段");
  });

  it("clears the previous course and ignores a stale response", async () => {
    let resolveOld!: (result: api.TeacherFinalProgress) => void;
    vi.mocked(api.loadTeacherFinalProgress)
      .mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }))
      .mockResolvedValueOnce({ ...example, course_id: "course-b", students: [] });
    const wrapper = mount(TeacherFinalProgress, { props: { accessToken: "teacher", courseId: "course-a" } });
    await wrapper.setProps({ courseId: "course-b" });
    await flushPromises();
    resolveOld(example);
    await flushPromises();
    expect(wrapper.text()).not.toContain("示例甲");
    expect(wrapper.text()).toContain("没有可显示的学生记录");
  });
});
