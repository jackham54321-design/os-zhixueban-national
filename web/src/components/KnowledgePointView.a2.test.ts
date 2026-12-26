import { flushPromises, mount } from "@vue/test-utils";
import { ref } from "vue";
import { uiOwnerKey } from "../uiPreferences";
import { createMemoryHistory } from "vue-router";
import { afterEach, expect, it, vi } from "vitest";
import { createAppRouter } from "../router";
import { launchLessonHelp } from "../courseAgentContext";
import { knowledgePointFixture, okJson, positionFixture } from "../test/fixtures";
import KnowledgePointView from "./KnowledgePointView.vue";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";
import ZeroTypingCheck from "./ZeroTypingCheck.vue";
import { getSyncUnitLesson, loadUnitLesson } from "../a2/unitRegistry";
import { processUnit } from "../a2/a2ProcessUnit";

const url = (id: string) => `/learn/points/${id}?courseId=course-1&stageId=STG-02-1`;
async function open({ mode = "beginner", binding = true, hash = "", kp = "KP-02-043",
  help = vi.fn(async () => false) } = {}) {
  const fetch = vi.fn<typeof window.fetch>(async (input, init) => {
    if (init?.method === "PUT") return okJson(positionFixture);
    if (String(input).includes("checkpoint-progress")) return okJson({ attempts: [] });
    const source_id = String(input).match(/OS408-[A-Z]{2}-KP-\d{2}|KP-\d{2}-\d{3}/)?.[0] ?? kp;
    return okJson({ ...knowledgePointFixture, source_id,
      past_exam_questions: mode === "exam_408" ? [{
        source_id: "past", year: 2024, exam_question_number: 1, prompt: "配套真题", question_sha256: "a".repeat(64),
        options: { A: "甲", B: "乙", C: "丙", D: "丁" }, verification_sources: [], capability_tags: []
      }] : [],
      course_path_binding_id: binding ? "binding-1" : null, stage_source_id: "STG-02-1",
      access_mode: mode === "teacher" ? "teacher_review_online" : "published",
      teaching_blocks: [
        { source_id: "intro", block_type: "paragraph", text: "原文内容", payload: null },
        ...(source_id === "KP-03-007" ? [{ source_id: "dispatch", block_type: "example",
          payload: { kind: "dispatch_compare_demo" } }] : []),
        { source_id: "formal", block_type: "example", payload: { kind: "checkpoint", prompt: "FORMAL_PRIVATE" } }
      ] });
  });
  vi.stubGlobal("fetch", fetch);
  const router = createAppRouter(createMemoryHistory());
  await router.push(url(kp) + (mode === "teacher" ? "" : "&pathType=" + mode) + hash);
  const w = mount(KnowledgePointView, { props: { accessToken: "test", refreshKey: 0 }, global: {
    plugins: [router], provide: { [launchLessonHelp as symbol]: help, [uiOwnerKey as symbol]: ref("test") }, stubs: { CourseAsset3D: true }
  } });
  await flushPromises();
  return { w, router, fetch, help };
}
afterEach(() => vi.unstubAllGlobals());

it.each(processUnit.lessons)("keeps one mounted renderer, hash access and saved position for $kp", async ({ kp }) => {
  const { w, router, fetch } = await open({ kp, hash: "#teaching-block-formal" });
  const formal = w.get("#formal-checkpoints");
  const checkpoint = formal.get("#teaching-block-formal");
  expect(checkpoint.attributes("data-block-kind")).toBe("checkpoint");
  expect(formal.get("#teaching-block-intro").attributes("data-block-kind")).toBe("exposition");
  expect(formal.classes()).toContain("a2-hide-exposition");
  expect(w.findAllComponents(TeachingBlockRenderer)).toHaveLength(1);
  expect(w.get("[data-a2-lesson]").attributes("data-a2-lesson")).toBe(kp);
  const rendererId = w.getComponent(TeachingBlockRenderer).vm.$.uid;
  const intro = formal.get("#teaching-block-intro").element;
  expect(w.find(".a2-prose-toggle").exists()).toBe(false);
  await router.push({ query: router.currentRoute.value.query, hash: "#teaching-block-intro" });
  await flushPromises();
  expect(formal.classes()).not.toContain("a2-hide-exposition");
  expect(w.find(".a2-prose-toggle").exists()).toBe(false);
  expect(w.findAllComponents(TeachingBlockRenderer)).toHaveLength(1);
  expect(w.getComponent(TeachingBlockRenderer).vm.$.uid).toBe(rendererId);
  expect(w.get("#teaching-block-intro").element).toBe(intro);
  expect(w.get("#teaching-block-formal").element).toBe(checkpoint.element);
  const saves = fetch.mock.calls.filter(([, init]) => init?.method === "PUT");
  expect(saves).toHaveLength(1);
  expect(JSON.parse(String(saves[0][1]?.body))).toMatchObject({ knowledge_point_source_id: kp, path_type: "beginner" });
  w.unmount();
});

it("reveals initial exposition deep links and collapses on a new point", async () => {
  const { w, router } = await open({ hash: "#teaching-block-intro" });
  expect(w.find(".a2-prose-toggle").exists()).toBe(false);
  expect(w.get("#formal-checkpoints").classes()).not.toContain("a2-hide-exposition");
  await router.push(url("KP-02-039"));
  await flushPromises();
  expect(w.find(".a2-prose-toggle").exists()).toBe(false);
  expect(w.get("#formal-checkpoints").classes()).toContain("a2-hide-exposition");
  w.unmount();
});

it.each(["teacher", "exam_408", "final_review"])("preserves the %s reader and only collapses student prose", async mode => {
  const { w, fetch } = await open({ mode });
  expect(w.find(".a2-prose-toggle").exists()).toBe(false);
  expect(w.find(".a2-hide-exposition").exists()).toBe(mode !== "teacher");
  expect(w.find("[data-a2-lesson]").exists()).toBe(mode !== "teacher");
  expect(w.get("#teaching-block-intro").text()).toContain("原文内容");
  expect(w.get("#teaching-block-formal").text()).toContain("FORMAL_PRIVATE");
  const renderer = w.getComponent(TeachingBlockRenderer);
  if (mode === "teacher") {
    expect(w.find(".teacher-review-banner").exists()).toBe(true);
    expect(renderer.props("checkpointContext")).toBeUndefined();
    expect(fetch.mock.calls.some(([, init]) => init?.method === "PUT")).toBe(false);
  } else expect(renderer.props("checkpointContext")?.path_type).toBe(mode);
  w.unmount();
});

it("cannot offer a handoff without a real binding", async () => {
  const { w, help } = await open({ binding: false });
  expect(w.getComponent(ZeroTypingCheck).props("canRequestHelp")).toBe(false);
  expect(help).not.toHaveBeenCalled();
  w.unmount();
});

it.each(["false", "throw", "success"])("awaits a single scoped prefill and handles %s", async outcome => {
  let finish!: () => void;
  const help = vi.fn(async () => {
    await new Promise<void>(resolve => { finish = resolve; });
    if (outcome === "throw") throw new Error("unavailable");
    return outcome === "success";
  });
  const { w } = await open({ help });
  const check = w.getComponent(ZeroTypingCheck);
  const button = (text: string) => check.findAll("button").find(b => b.text() === text)!;
  const click = (text: string) => button(text).trigger("click");
  await click("锁定预测");
  await click("我想好了，逐条判断");
  for (const v of check.props("check").scenarios[0].verdicts) await click(v.holds ? "不成立" : "成立");
  await check.get("[data-option]").trigger("click");
  await click("确定");
  await click("提交自测");
  expect(help).not.toHaveBeenCalled();
  const label = "问助教（AI 语境纠偏）";
  await click(label);
  expect(button(label).attributes("disabled")).toBeDefined();
  expect(help).toHaveBeenCalledExactlyOnceWith(w.getComponent(TeachingBlockRenderer).props("checkpointContext"),
    expect.stringMatching(/^我在「.*先不要直接给结论。$/s));
  expect(JSON.stringify(help.mock.calls)).not.toContain("FORMAL_PRIVATE");
  finish();
  await flushPromises();
  expect(button(label).attributes("disabled")).toBeUndefined();
  expect(check.find("[data-local-explanation]").exists()).toBe(outcome !== "success");
  expect(check.text().includes("助教暂未自动填入草稿")).toBe(outcome !== "success");
  w.unmount();
});

it.each([
  ["exam_408", "OS408-PT-KP-06"], ["final_review", "KP-02-043"]
])("keeps the real %s source and stage for help with a canonical lesson", async (mode, kp) => {
  const { w, help } = await open({ mode, kp });
  const check = w.getComponent(ZeroTypingCheck);
  expect(check.props("check").kp).toBe("KP-02-043");
  check.vm.$emit("request-help", { lessonTitle: "线程", prompt: "预测", pickedLabels: [], actualLabels: [], belief: "误区" });
  await flushPromises();
  expect(help).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({
    path_type: mode, knowledge_point_source_id: kp, stage_source_id: "STG-02-1", course_path_binding_id: "binding-1"
  }), expect.stringContaining("误区"));
  if (mode === "exam_408") {
    expect(w.get(".past-exam-prompt").text()).toBe("配套真题");
    expect(w.get("[data-action=practice-this-408-lesson]").attributes("href")).toContain("pathType=exam_408");
  }
  w.unmount();
});

it("leaves the original renderer available when the chapter has no matching lesson", async () => {
  const { w } = await open({ kp: "KP-08-999" });
  await vi.dynamicImportSettled();
  expect(w.find("[data-a2-lesson]").exists()).toBe(false);
  expect(w.get("#formal-checkpoints").classes()).not.toContain("a2-hide-exposition");
  expect(w.get("#teaching-block-intro").text()).toContain("原文内容");
  w.unmount();
});

it("ignores late chapter loads and reuses the cached CPU lesson with both labs and citation access", async () => {
  const kp = "KP-03-007";
  const base = processUnit.lessons[0];
  const lesson = { ...base, kp, zero_typing_check: { ...base.zero_typing_check, kp },
    visual: { kind: "stepper", caption: "调度", section_id: "story",
      steps: [{ label: "开始", status: "就绪", boxes: [{ title: "甲", value: "等待", active: true }] }] } };
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  vi.doMock("../data/units/ch03.json", async () => {
    await gate;
    return { default: { schema: 1, chapter: 3, lessons: [lesson] } };
  });
  try {
    const { w, router } = await open({ kp });
    expect(getSyncUnitLesson(kp)).toBeUndefined();
    await router.push(url("KP-02-039"));
    await flushPromises();
    release();
    await vi.dynamicImportSettled();
    expect(w.get("[data-a2-lesson]").attributes("data-a2-lesson")).toBe("KP-02-039");
    expect(getSyncUnitLesson("OS408-SC-KP-02")).toEqual(lesson);
    expect(await loadUnitLesson(kp)).toBe(getSyncUnitLesson(kp));
    await router.push(url(kp));
    await flushPromises();
    expect(w.get("[data-a2-lesson]").attributes("data-a2-lesson")).toBe(kp);
    expect(w.get("#formal-checkpoints").classes()).toContain("a2-hide-exposition");
    expect(w.get("[data-dispatch-lab] iframe").classes()).toContain("dispatch-html-demo");
    expect(w.find(".exam408-scheduling-lab .cpu-case").exists()).toBe(true);
    await router.push(url(kp) + "#teaching-block-intro");
    await flushPromises();
    expect(w.get("#formal-checkpoints").classes()).not.toContain("a2-hide-exposition");
    w.unmount();
  } finally {
    release();
    vi.doUnmock("../data/units/ch03.json");
  }
});
