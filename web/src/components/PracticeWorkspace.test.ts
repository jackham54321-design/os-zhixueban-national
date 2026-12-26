import { flushPromises, mount } from "@vue/test-utils";
import { createMemoryHistory, createRouter } from "vue-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { loadLearningOverview, loadFinalReview } from "../api";
import { bindAuthenticatedSession } from "../authSession";
import { assessmentSession, assessmentSnapshot, reserveAssessment, resolveAssessment, type AssessmentScope } from "../assessmentIntent";
import { courseFixture, stageFixture } from "../test/fixtures";
import PracticeWorkspace from "./PracticeWorkspace.vue";
import scope from "../data/finalReviewScope.json";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return { ...actual, loadLearningOverview: vi.fn(), loadFinalReview:vi.fn() };
});

async function mountAt(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: "/learn/practice/:stageId", name: "practice", component: PracticeWorkspace },
      { path: "/learn/history", name: "learning-history", component: { template: "<div>history</div>" } },
      { path: "/learn/stages/:stageId", name: "stage-roadmap", component: { template: "<div>stage</div>" } }
    ]
  });
  await router.push(path);
  await router.isReady();
  const wrapper = mount(PracticeWorkspace, {
    props: { accessToken: "token" },
    global: {
      plugins: [router],
      stubs: {
        StageTestPanel: {
          props: ["target"],
          template: '<div data-practice-target>{{ target?.stage?.source_id }}:{{ target?.course?.content_version_id }}</div>'
        }
      }
    }
  });
  await flushPromises();
  return { wrapper, router };
}

describe("PracticeWorkspace", () => {
  beforeEach(() => {
    localStorage.clear();
    bindAuthenticatedSession("token", "synthetic-student");
    Object.defineProperty(navigator, "locks", { configurable: true, value: {
      request: <T>(_key: string, callback: () => T | Promise<T>) => Promise.resolve(callback())
    } });
    vi.mocked(loadFinalReview).mockReset();
    vi.mocked(loadLearningOverview).mockReset().mockResolvedValue([{
      ...courseFixture,
      available_paths: ["beginner"],
      stages: [stageFixture]
    }]);
  });

  it("reopens the exact prior chapter practice even when its remaining pool has shrunk", async () => {
    const receiptScope: AssessmentScope = { userId: "synthetic-student", courseId: courseFixture.course_id,
      versionId: courseFixture.content_version_id, stageId: "FINAL-REVIEW-CHAPTER-1",
      pathType: "final_review", mode: "chapter_practice", chapterOrder: 1, questionCount: 20 };
    let intent = await reserveAssessment(receiptScope, assessmentSnapshot(receiptScope));
    intent = await assessmentSession(intent, async () => "session-1");
    await resolveAssessment(intent, "attempt-1");
    vi.mocked(loadLearningOverview).mockResolvedValue([{ ...courseFixture, available_paths: ["final_review"] }]);
    vi.mocked(loadFinalReview).mockResolvedValue({ practice_chapters: [{ chapter_order: 1,
      chapter: "进程管理", available: false, minimum_question_count: 10, available_question_count: 8 }] } as never);
    const base = `/learn/practice/FINAL-REVIEW-CHAPTER-1?courseId=${courseFixture.course_id}` +
      `&version=${courseFixture.content_version_id}&mode=chapter_practice&pathType=final_review&chapterOrder=1`;
    const restored = await mountAt(`${base}&questionCount=20`);
    expect(restored.wrapper.find("[data-practice-target]").exists()).toBe(true);
    restored.wrapper.unmount();
    const changed = await mountAt(`${base}&questionCount=19`);
    expect(changed.wrapper.find("[data-practice-target]").exists()).toBe(false);
    changed.wrapper.unmount();
    bindAuthenticatedSession("token", "synthetic-student-b");
    const other = await mountAt(`${base}&questionCount=20`);
    expect(other.wrapper.find("[data-practice-target]").exists()).toBe(false);
    other.wrapper.unmount();
  });

  it('checks the real current binding even when a direct route claims another version',async()=>{
    vi.mocked(loadLearningOverview).mockResolvedValue([{...courseFixture,course_id:scope.course_id,content_version_id:scope.content_version_id,available_paths:['final_review']}]);
    const {wrapper}=await mountAt(`/learn/practice/FINAL-REVIEW?courseId=${scope.course_id}&version=claimed-new-version&mode=final_review&pathType=final_review`);
    expect(loadLearningOverview).toHaveBeenCalledOnce();
    expect(loadFinalReview).not.toHaveBeenCalled();
    expect(wrapper.find('[data-practice-target]').exists()).toBe(false);
    expect(wrapper.get('[role="alert"]').text()).toContain('已核实的本校讲解与习题');wrapper.unmount();
  });

  it("loads a directly addressed current-version stage after a refresh", async () => {
    const path = `/learn/practice/${stageFixture.source_id}?courseId=${courseFixture.course_id}&version=${courseFixture.content_version_id}&mode=stage&pathType=beginner`;
    const first = await mountAt(path);
    expect(first.wrapper.get("[data-practice-target]").text()).toContain(stageFixture.source_id);
    first.wrapper.unmount();

    const second = await mountAt(path);
    expect(second.wrapper.get("[data-practice-target]").text()).toContain(courseFixture.content_version_id);
  });

  it.each([
    ['FINAL-REVIEW','final_review','final_review'],
    ['FINAL-REVIEW-CHAPTER-1','chapter_practice','final_review'],
    ['FINAL-REVIEW-CHAPTER-1','stage','beginner'],
    ['any-stage','stage','final_review'],
  ])("isolates the old school-final direct route before requesting a pool: %s/%s/%s", async (stage,mode,pathType) => {
    const { wrapper } = await mountAt(`/learn/practice/${stage}?courseId=${scope.course_id}&version=${scope.content_version_id}&mode=${mode}&pathType=${pathType}`);
    expect(loadLearningOverview).not.toHaveBeenCalled();
    expect(wrapper.find('[data-practice-target]').exists()).toBe(false);
    expect(wrapper.get('[role="alert"]').text()).toContain('已核实的本校讲解与习题');
    expect(wrapper.get('a[href^="/learn/final"]').attributes('href')).toContain(scope.course_id);
    wrapper.unmount();
  });

  it("does not load an old-version answer sheet as current practice", async () => {
    const { wrapper } = await mountAt(
      `/learn/practice/${stageFixture.source_id}?courseId=${courseFixture.course_id}&version=old-version&mode=stage&pathType=beginner`
    );
    expect(wrapper.find("[data-practice-target]").exists()).toBe(false);
    expect(wrapper.get("[role='alert']").text()).toContain("旧答卷请到学习历史中查看");
  });
});
