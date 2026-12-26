import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter, RouterView } from "vue-router";
import type { ExamTrainingAttempt, ExamTrainingCatalog, ExamTrainingQuestion, ExamTrainingResultQuestion } from "../api";
import { okJson } from "../test/fixtures";
import { mountWithRouter } from "../test/mountWithRouter";
import Exam408TrainingWorkspace from "./Exam408TrainingWorkspace.vue";

const mc: ExamTrainingQuestion = {
  source_id: "TRUE-2026-23", year: 2026, number: 23, question_type: "single_choice", topic: "进程管理",
  prompt: "判断进程状态", options: { A: "就绪", B: "阻塞", C: "运行", D: "结束" }, parts: [], figures: [], answer_status: "verified"
};
const comp: ExamTrainingQuestion = {
  ...mc, source_id: "SUP-2026-45", number: 45, question_type: "comprehensive", options: null,
  prompt: "写出同步方案", parts: [{ number: 1, label: "（1）", prompt: "列出初值" }, { number: 2, label: "（2）", prompt: "写出伪代码" }],
  prompt_blocks: [{ kind: "paragraph", text: "队列容量为 3。" }, { kind: "code", text: "while (true) { produce(); }" }],
  verification_parts: [1]
};
function fixture(questions = [mc]): ExamTrainingAttempt {
  return { id: "attempt-1", course_id: "course-1", content_version_id: "version-1", mode: "year", year: 2026, topic: null, revision: 0, status: "draft", questions, drafts: [], submissions: [] };
}
function prepare(questions = [mc], enabled = false, reviewPositions: ExamTrainingResultQuestion["review_positions"] = []) {
  let stored = fixture(questions);
  const catalog: ExamTrainingCatalog = { course_id: "course-1", content_version_id: "version-1", questions, exam_feedback_enabled: enabled };
  const requests: Array<{ url: string; method: string; body: Record<string, unknown> }> = [];
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const url = String(input); const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : {};
    requests.push({ url, method, body });
    if (url.includes("/catalog")) return okJson(catalog);
    if (url.endsWith("/practice-attempts?course_id=course-1")) return okJson({ items: [{ ...stored }] });
    if (url.endsWith("/practice-attempts") && method === "POST") return okJson(stored);
    if (url.includes("/draft")) {
      stored.revision++;
      const sourceId = url.split("/answers/")[1]!.split("/")[0]!;
      stored.drafts = [...stored.drafts.filter(d => d.source_id !== sourceId), { source_id: sourceId, revision: stored.revision, response: body.response as never, skipped: body.skipped as boolean }];
      return okJson({ attempt_id: stored.id, revision: stored.revision, status: "draft" });
    }
    if (url.endsWith("/submit")) {
      const sourceId = (body.question_source_ids as string[])[0]!;
      const q = questions.find(q => q.source_id === sourceId)!;
      const result = { formal_score: null, questions: [{ source_id: sourceId, question_type: q.question_type, response: stored.drafts.find(d => d.source_id === sourceId)?.response ?? null, skipped: false, status: q.question_type === "comprehensive" ? "needs_review" : "correct", correct: q.question_type === "comprehensive" ? null : true, standard_answer: "A", reference_explanation: { answer_logic: "核验推导", decision_rule: "先区分状态", option_analysis: {}, trap_analysis: [] } }] };
      Object.assign(result.questions[0]!, { review_positions: reviewPositions });
      stored.submissions.push({ id: "submission-1", revision: stored.revision, submitted_at: "2026-10-02T12:00:00Z", result: result as never });
      return okJson({ submission_id: "submission-1", ...result });
    }
    if (url.endsWith("/practice-attempts/attempt-1")) return okJson(stored);
    if (url.includes("/verification?")) return okJson({ schema_version: "exam-program-verification-v1", submission_id: "submission-1", content_version_id: "version-1", revision: stored.revision, model_called: false, formal_score: null, questions: [{ policy_version: "exam-program-verification-v1", source_id: new URL(url, "http://fixture").searchParams.get("question_source_id"), status: "unsupported", origin: "program", formal_score: null, parts: [], coverage_note: "未匹配结构，不代表作答正确或错误。" }] });
    if (url.includes("/feedback")) return okJson({ interaction_id: "feedback-1", status: "completed", result: { schema_version: "exam-answer-feedback-v1", publication_policy: "exam-program-verification-v1", model_text_published: false, points: [{ source_id: questions[0]!.source_id, completed_points: ["已列出初值"], missing_problems: [], reasons: ["与容量条件相符"], next_step: "再核对 P/V 顺序", evidence_refs: [questions[0]!.source_id] }] } });
    if (url.endsWith("/self-review")) return okJson({ marked_comp: body.marked_comp });
    if (url.endsWith("/reference-view")) return okJson({ reference_viewed: true });
    throw new Error(`Unexpected test URL: ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { requests, fetchMock, setStored(value: ExamTrainingAttempt) { stored = value; }, stored, catalog };
}
async function begin() {
  const wrapper = await mountWithRouter(Exam408TrainingWorkspace, "/learn/408/practice?courseId=course-1");
  await flushPromises();
  await wrapper.findAll("button").find(b => b.text() === "开始新练习")!.trigger("click");
  await flushPromises(); return wrapper;
}
function button(wrapper: Awaited<ReturnType<typeof begin>>, label: string) {
  return wrapper.findAll("button").find(b => b.text() === label)!;
}

async function mountRouted(path: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: "/learn/408/practice", component: Exam408TrainingWorkspace }]
  });
  await router.push(path);
  await router.isReady();
  const wrapper = mount({ components: { RouterView }, template: "<RouterView />" }, {
    global: { plugins: [router] }
  });
  await flushPromises();
  return { router, wrapper, workspace: wrapper.findComponent(Exam408TrainingWorkspace) };
}

describe("Exam408TrainingWorkspace", () => {
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
  it("keeps a self-review per revision across navigation and warns until it is saved", async () => {
    const data = prepare([comp, mc]);
    const result = { formal_score:null, questions:[{
      source_id:comp.source_id, question_type:comp.question_type, response:null,
      skipped:true, status:"needs_review", correct:null, standard_answer:null, reference_explanation:null
    }] };
    data.stored.submissions = [1,2].map(revision=>({
      id:"self-"+revision, revision, submitted_at:"2026-10-02T12:00:00Z", result
    }));
    const w = await begin();
    const note = () => w.get<HTMLTextAreaElement>("#exam-training-self-note");
    const mark = () => w.get<HTMLInputElement>(".exam-training-self-review input");
    const unload = () => {
      const event = new Event("beforeunload", {cancelable:true});
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    await note().setValue("第二次的自评");
    await mark().setValue(true);
    expect(unload()).toBe(true);
    await w.get(".exam-training-paper select").setValue("self-1");
    expect(note().element.value).toBe("");
    expect(mark().element.checked).toBe(false);
    await w.findAll(".exam-training-questions button")[1].trigger("click");
    await flushPromises();
    expect(button(w,"开始新练习").attributes("disabled")).toBeDefined();
    await w.findAll(".exam-training-questions button")[0].trigger("click");
    await flushPromises();
    expect(note().element.value).toBe("第二次的自评");
    expect(mark().element.checked).toBe(true);
    data.fetchMock.mockRejectedValueOnce(new Error("offline"));
    await button(w,"保存自评").trigger("click");await flushPromises();
    expect(unload()).toBe(true);
    expect(note().element.value).toBe("第二次的自评");
    await button(w,"保存自评").trigger("click");await flushPromises();
    expect(unload()).toBe(false);
    expect(data.requests.find(r=>r.url.endsWith("/self-2/self-review"))?.body)
      .toMatchObject({question_source_id:comp.source_id,marked_comp:true,note:"第二次的自评"});
    w.unmount();
  });
  it("lets a saved exercise open when history is offline and retries only the list",async()=>{
    const data=prepare();
    const original=data.fetchMock.getMockImplementation()!;
    let offline=true;
    data.fetchMock.mockImplementation((input,init)=>offline && String(input).includes("practice-attempts?") ?
      Promise.reject(new Error("offline")) : original(input,init));
    const w=await mountWithRouter(Exam408TrainingWorkspace,"/learn/408/practice?courseId=course-1&attempt=attempt-1");
    await flushPromises();
    await w.get("input[type=radio]").setValue();
    offline=false;
    await button(w,"重试读取历史").trigger("click"); await flushPromises();
    expect(w.get<HTMLInputElement>("input[type=radio]").element.checked).toBe(true);
    expect(w.find(".exam-training-history").exists()).toBe(true);
    expect(data.requests.filter(r=>r.url.endsWith("/attempt-1"))).toHaveLength(1);
    expect(data.requests.some(r=>r.method==="POST")).toBe(false);
    w.unmount();
  });
  it("warns on a browser unload only while answers are unsaved and unregisters on leave", async () => {
    prepare();
    const wrapper = await begin();
    const beforeEdit = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(beforeEdit);
    expect(beforeEdit.defaultPrevented).toBe(false);
    await wrapper.get("input[type=radio]").setValue();
    const unsaved = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(unsaved);
    expect(unsaved.defaultPrevented).toBe(true);
    await button(wrapper, "保存草稿").trigger("click");
    await flushPromises();
    const saved = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(saved);
    expect(saved.defaultPrevented).toBe(false);
    await wrapper.get("input[type=radio]").setValue();
    wrapper.unmount();
    const departed = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(departed);
    expect(departed.defaultPrevented).toBe(false);
  });
  it("keeps a dirty answer when a same-component course transition is refused", async () => {
    prepare();
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const { router, wrapper, workspace } = await mountRouted(
      "/learn/408/practice?courseId=course-1&attempt=attempt-1&question=TRUE-2026-23"
    );
    await workspace.get("input[type=radio]").setValue();

    await router.push("/learn/408/practice?courseId=course-2");
    await flushPromises();

    expect(confirm).toHaveBeenCalledOnce();
    expect(router.currentRoute.value.query.courseId).toBe("course-1");
    expect((workspace.vm as any).$?.setupState.hasDirty).toBe(true);
    wrapper.unmount();
  });
  it("follows an in-place question query change without replacing other drafts", async () => {
    prepare([mc, comp]);
    const { router, wrapper, workspace } = await mountRouted(
      "/learn/408/practice?courseId=course-1&attempt=attempt-1&question=TRUE-2026-23"
    );
    await workspace.get("input[type=radio]").setValue();
    await router.push(
      "/learn/408/practice?courseId=course-1&attempt=attempt-1&question=SUP-2026-45"
    );
    await flushPromises();

    expect(workspace.text()).toContain("第 45 题");
    expect((workspace.vm as any).$?.setupState.forms[mc.source_id].response).toBe("A");
    wrapper.unmount();
  });
  it("loads only an answer-free catalog and does not request AI on mount", async () => {
    const { requests } = prepare([mc], true); const wrapper = await begin();
    expect(wrapper.text()).toContain("判断进程状态");
    expect(wrapper.text()).not.toContain("核验答案");
    expect(requests.some(r => r.url.includes("feedback"))).toBe(false);
    expect(button(wrapper, "提交当前题").attributes("disabled")).toBeDefined();
    wrapper.unmount();
  });
  it("passes explicit type and answer-state filters and shows historical count boundaries", async () => {
    const data = prepare([mc, comp]);
    data.catalog.frequency_windows = [{ label: "全部18年", start_year: 2009, end_year: 2026,
      question_count: 2, single_choice_count: 1, comprehensive_count: 1,
      topic_counts: [{ topic: "进程管理", count: 2 }], scope_note: "历史题次，不是未来命题概率。" }];
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace, "/learn/408/practice?courseId=course-1");
    await flushPromises();
    await wrapper.findAll("select")[2]!.setValue("comprehensive");
    await wrapper.findAll("select")[3]!.setValue("verified");
    expect(wrapper.text()).toContain("当前筛选 1 题");
    expect(wrapper.text()).toContain("不是未来命题概率");
    await button(wrapper, "开始新练习").trigger("click"); await flushPromises();
    expect(data.requests.find(r => r.method === "POST")?.body).toMatchObject({
      question_type: "comprehensive", answer_status: "verified", year: 2026,
    });
    wrapper.unmount();
  });
  it("saves a partial comprehensive draft, requires all parts or explicit skips, and submits only this question", async () => {
    const { requests } = prepare([comp, mc]); const wrapper = await begin();
    expect(wrapper.get("pre").text()).toContain("produce()");
    await wrapper.get("#training-part-1").setValue("empty=3");
    expect(button(wrapper, "提交当前题").attributes("disabled")).toBeDefined();
    await button(wrapper, "保存草稿").trigger("click"); await flushPromises();
    const saved = requests.find(r => r.method === "PUT")!;
    expect(saved.body.expected_revision).toBe(0);
    expect(saved.body.response).toEqual({ "1": { response: "empty=3", skipped: false }, "2": { response: "", skipped: false } });
    await wrapper.findAll(".exam-training-parts input[type=checkbox]")[1]!.setValue(true);
    await flushPromises();
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    expect(requests.find(r => r.url.endsWith("/submit"))?.body).toEqual({ expected_revision: 2, question_source_ids: [comp.source_id] });
    expect(wrapper.text()).toContain("综合题待自评");
    expect(wrapper.text()).not.toContain("核验推导");
    expect(wrapper.find('[aria-label="AI 辅助点评"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("本题支持第 1 问的限定片段");
    wrapper.unmount();
  });
  it("reveals only a submitted snapshot and calls AI only after an explicit click", async () => {
    const { requests } = prepare([mc], true); const wrapper = await begin();
    await wrapper.get("input[type=radio]").setValue();
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    expect(requests.some(r => r.url.includes("feedback"))).toBe(false);
    await button(wrapper, "查看参考推导与自查要点").trigger("click");
    await flushPromises();
    expect(wrapper.get("#exam-training-reference").text()).toContain("核验推导");
    await button(wrapper, "主动请求本次作答点评").trigger("click"); await flushPromises();
    expect(requests.filter(r => r.url.includes("feedback"))).toHaveLength(1);
    expect(wrapper.text()).toContain("再核对 P/V 顺序");
    wrapper.unmount();
  });
  it("shows per-part remediation links only inside the submitted reference", async () => {
    prepare([comp], false, [{
      parts: [1, 2], point_source_id: "OS408-SD-KP-04", lesson_title: "生产者消费者",
      method: "区分容量与访问冲突", focus: "资源与前驱", block_source_id: "OS408-SD-L04-V2-B08",
      url: "/learn/points/OS408-SD-KP-04?courseId=course-1&pathType=exam_408&stageId=stage-1#teaching-block-OS408-SD-L04-V2-B08",
    }, {
      kind: "reference", parts: [1], lesson_title: "本题完整条件", method: "特殊容量条件",
      focus: "本题参考", url: "#exam-training-reference-part-1",
    }]); const wrapper = await begin();
    await wrapper.get("#training-part-1").setValue("empty=3");
    await wrapper.get("#training-part-2").setValue("先等资源再取锁");
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    expect(wrapper.text()).not.toContain("区分容量与访问冲突");
    await button(wrapper, "查看参考推导与自查要点").trigger("click"); await flushPromises();
    expect(wrapper.text()).toContain("区分容量与访问冲突");
    expect(wrapper.findAll("a").some(a => a.attributes("href")?.includes("#teaching-block-OS408-SD-L04-V2-B08"))).toBe(true);
    const referenceLink = wrapper.get("a[data-remediation-reference]");
    expect(referenceLink.attributes("href")).toBe("#exam-training-reference-part-1");
    const originalQuery = { ...wrapper.vm.$router.currentRoute.value.query };
    await referenceLink.trigger("click"); await flushPromises();
    expect(wrapper.vm.$router.currentRoute.value.query).toEqual(originalQuery);
    expect(wrapper.text()).toContain("区分容量与访问冲突");
    wrapper.unmount();
  });
  it("restores server drafts by URL without creating another attempt", async () => {
    const data = prepare(); data.stored.revision = 4; data.stored.drafts = [{ source_id: mc.source_id, revision: 4, response: "B", skipped: false }];
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace, "/learn/408/practice?courseId=course-1&attempt=attempt-1");
    await flushPromises();
    expect((wrapper.findAll("input[type=radio]")[1]!.element as HTMLInputElement).checked).toBe(true);
    expect(wrapper.text()).toContain("修订 4");
    expect(data.requests.some(r => r.method === "POST")).toBe(false);
    wrapper.unmount();
  });
  it("keeps the selected question in the URL so refresh restores that question", async () => {
    prepare([mc, comp]); const wrapper = await begin();
    await wrapper.findAll(".exam-training-questions button").find(b => b.text().includes("45"))!.trigger("click");
    await flushPromises();
    expect(wrapper.vm.$router.currentRoute.value.query.question).toBe(comp.source_id);
    expect(wrapper.text()).not.toContain("新练习已创建");
    const path = wrapper.vm.$router.currentRoute.value.fullPath;
    wrapper.unmount();
    const restored = await mountWithRouter(Exam408TrainingWorkspace, path);
    await flushPromises();
    expect(restored.find("#training-part-1").exists()).toBe(true);
    expect(restored.text()).toContain("2026 年第 45 题");
    expect(restored.text()).toContain("列出初值");
    restored.unmount();
  });
  it("replaces an obsolete question query when starting a new group", async () => {
    prepare([mc, comp]);
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace,
      "/learn/408/practice?courseId=course-1&question=OLD-2014-46");
    await flushPromises();
    await button(wrapper, "开始新练习").trigger("click"); await flushPromises();
    expect(wrapper.vm.$router.currentRoute.value.query.question).toBe(mc.source_id);
    expect(wrapper.text()).toContain("判断进程状态");
    wrapper.unmount();
  });
  it("retains local text on a revision conflict and prevents an overwrite", async () => {
    const data = prepare([comp]); const wrapper = await begin();
    const original = data.fetchMock.getMockImplementation()!;
    data.fetchMock.mockImplementation((input, init) => init?.method === "PUT"
      ? Promise.resolve(new Response(JSON.stringify({ detail: { code: "draft_revision_conflict" } }), { status: 409, headers: { "Content-Type": "application/json" } })) : original(input, init));
    await wrapper.get("#training-part-1").setValue("我需要保留的文字");
    await button(wrapper, "保存草稿").trigger("click"); await flushPromises();
    expect((wrapper.get("#training-part-1").element as HTMLTextAreaElement).value).toBe("我需要保留的文字");
    expect(wrapper.get("[role=alert]").text()).toContain("不能直接覆盖");
    expect(button(wrapper, "保存草稿").attributes("disabled")).toBeDefined();
    expect(button(wrapper, "核对服务器修订").exists()).toBe(true);
    wrapper.unmount();
  });
  it("keeps historical attempts read-only while preserving their submitted answers", async () => {
    const data = prepare(); data.stored.content_version_id = "old-version"; data.stored.is_historical = true;
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace, "/learn/408/practice?courseId=course-1&attempt=attempt-1");
    await flushPromises(); expect(wrapper.text()).toContain("历史版本 · 只读回看");
    expect(button(wrapper, "保存草稿").attributes("disabled")).toBeDefined();
    expect(wrapper.get("fieldset").attributes("disabled")).toBeDefined();
    wrapper.unmount();
  });
  it("links a new retry to the selected immutable submission", async () => {
    const { requests } = prepare(); const wrapper = await begin();
    await wrapper.get("input[type=radio]").setValue();
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    await button(wrapper, "新建本题重练（保留旧提交）").trigger("click"); await flushPromises();
    const created = requests.filter(r => r.method === "POST" && r.url.endsWith("/practice-attempts"));
    expect(created.at(-1)?.body.retry_of_submission_id).toBe("submission-1");
    expect(created.at(-1)?.body.question_source_id).toBe(mc.source_id);
    wrapper.unmount();
  });
  it.each(["unmount", "scope"])("ignores a deferred create response after %s cancellation", async (cancellation) => {
    const data = prepare();
    let resolveCreate!: (response: Response) => void;
    const pending = new Promise<Response>(resolve => { resolveCreate = resolve; });
    const original = data.fetchMock.getMockImplementation()!;
    data.fetchMock.mockImplementation((input, init) => init?.method === "POST" && String(input).endsWith("/practice-attempts")
      ? pending : original(input, init));
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace, "/learn/408/practice?courseId=course-1");
    await flushPromises();
    const replace = vi.spyOn(wrapper.vm.$router, "replace");
    await button(wrapper, "开始新练习").trigger("click");
    if (cancellation === "unmount") wrapper.unmount();
    else { await wrapper.setProps({ accessToken: "replacement-token" }); await flushPromises(); }
    resolveCreate(okJson(fixture()));
    await flushPromises();
    expect(replace).not.toHaveBeenCalled();
    if (cancellation === "scope") {
      expect(wrapper.text()).not.toContain("新练习已创建");
      expect(wrapper.find("input[type=radio]").exists()).toBe(false);
      wrapper.unmount();
    }
  });
  it("clears the retry parent from the route only after a successful creation", async () => {
    const { requests } = prepare();
    const wrapper = await mountWithRouter(Exam408TrainingWorkspace,
      `/learn/408/practice?courseId=course-1&question=${mc.source_id}&retryOf=parent-submission`);
    await flushPromises();
    const router = wrapper.vm.$router;
    expect(router.currentRoute.value.query.retryOf).toBe("parent-submission");
    await button(wrapper, "开始这道题的当前版本重练").trigger("click");
    await flushPromises();
    expect(requests.find(r => r.method === "POST")?.body.retry_of_submission_id).toBe("parent-submission");
    expect(router.currentRoute.value.query.retryOf).toBeUndefined();
    expect(router.currentRoute.value.query.attempt).toBe("attempt-1");
    wrapper.unmount();
  });
  it("verifies only an explicitly selected submitted snapshot while AI stays off", async () => {
    const data = prepare([comp]); const wrapper = await begin();
    expect(data.requests.some(r => r.url.includes("verification"))).toBe(false);
    expect(wrapper.find('[aria-label="不调用模型的程序核验"]').exists()).toBe(false);
    await wrapper.get("#training-part-1").setValue("条件A");
    await wrapper.get("#training-part-2").setValue("条件B");
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    expect(data.requests.some(r => r.url.includes("verification"))).toBe(false);
    expect(wrapper.find('[aria-label="AI 辅助点评"]').exists()).toBe(false);
    expect(wrapper.text()).toContain("本题支持第 1 问的限定片段");
    await button(wrapper, "程序核验本次作答（不调用模型）").trigger("click"); await flushPromises();
    const requested = data.requests.find(r => r.url.includes("verification"))!;
    expect(requested.method).toBe("GET");
    expect(requested.url).toContain("/submissions/submission-1/verification?question_source_id=SUP-2026-45");
    expect(wrapper.text()).toContain("未匹配结构，不代表作答正确或错误");
    expect(wrapper.text()).toContain("不包含之后编辑的草稿");
    expect(data.requests.some(r => r.url.includes("feedback"))).toBe(false);
    await wrapper.get("#training-part-1").setValue("新草稿");
    expect(wrapper.text()).toContain("核验仍绑定旧提交");
    wrapper.unmount();
  });
  it.each([undefined, []])("keeps unsupported questions usable without a verification or closed AI entry (%s)", async (parts) => {
    const data = prepare([{ ...comp, verification_parts: parts }]);
    const wrapper = await begin();
    await wrapper.get("#training-part-1").setValue("A");
    await wrapper.get("#training-part-2").setValue("B");
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    expect(wrapper.find('[aria-label="不调用模型的程序核验"]').exists()).toBe(false);
    expect(wrapper.find('[aria-label="AI 辅助点评"]').exists()).toBe(false);
    expect(wrapper.find("#exam-training-self-note").exists()).toBe(true);
    expect(button(wrapper, "查看参考推导与自查要点").exists()).toBe(true);
    expect(data.requests.some(r => r.url.includes("verification") || r.url.includes("feedback"))).toBe(false);
    wrapper.unmount();
  });
  it.each(["scope", "unmount"])("does not publish a late verification after %s change", async (change) => {
    const data = prepare([comp]); const wrapper = await begin();
    await wrapper.get("#training-part-1").setValue("A");
    await wrapper.get("#training-part-2").setValue("B");
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    let release!: (response: Response) => void;
    const pending = new Promise<Response>(resolve => { release = resolve; });
    const original = data.fetchMock.getMockImplementation()!;
    data.fetchMock.mockImplementation((input, init) => String(input).includes("verification?") ? pending : original(input, init));
    await button(wrapper, "程序核验本次作答（不调用模型）").trigger("click");
    if (change === "unmount") wrapper.unmount();
    else { await wrapper.setProps({ accessToken: "new-scope" }); await flushPromises(); }
    release(okJson({ schema_version: "exam-program-verification-v1", submission_id: "submission-1", content_version_id: "version-1", model_called: false, questions: [{ source_id: comp.source_id, coverage_note: "STALE_VERIFICATION_SENTINEL" }] }));
    await flushPromises();
    expect(wrapper.text()).not.toContain("STALE_VERIFICATION_SENTINEL");
    if (change === "scope") wrapper.unmount();
  });
  it("suppresses legacy model prose without a publication-policy receipt", async () => {
    const data = prepare([mc], true); const original = data.fetchMock.getMockImplementation()!;
    data.fetchMock.mockImplementation((input, init) => String(input).includes("/feedback") ? Promise.resolve(okJson({ interaction_id: "legacy", status: "completed", result: { schema_version: "exam-answer-feedback-v1", points: [{ source_id: mc.source_id, completed_points: [], missing_problems: ["无依据不给分"], reasons: [], next_step: "先读y再保护", evidence_refs: [mc.source_id] }] } })) : original(input, init));
    const wrapper = await begin();
    await wrapper.get("input[type=radio]").setValue();
    await button(wrapper, "提交当前题").trigger("click"); await flushPromises();
    await button(wrapper, "主动请求本次作答点评").trigger("click"); await flushPromises();
    expect(wrapper.text()).not.toContain("先读y再保护");
    expect(wrapper.text()).not.toContain("无依据不给分");
    expect(wrapper.text()).toContain("原模型文字不展示");
    wrapper.unmount();
  });
});
