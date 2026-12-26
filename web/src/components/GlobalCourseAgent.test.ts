import { flushPromises, mount, type VueWrapper } from '@vue/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createMemoryHistory, createRouter } from 'vue-router';
import { ApiError } from '../api';
import * as api from '../courseAgentApi';
import type { AgentPageContribution } from '../courseAgentContext';
import { readAgentDraft } from '../courseAgentDraft';
import { assessmentSession, assessmentSnapshot, cancelAssessment, reserveAssessment, resolveAssessment, type AssessmentScope } from '../assessmentIntent';
import GlobalCourseAgent from './GlobalCourseAgent.vue';
import {studioEnabled} from '../motionStudio';

vi.mock('../courseAgentApi', () => Object.fromEntries([
  'agentAnswerHistory', 'agentAsk', 'agentConsent', 'agentConversation', 'agentConversations',
  'agentCourses', 'agentEditMemory', 'agentForgetConversation', 'agentForgetMemory', 'agentMemories',
  'agentPolicy', 'agentRequestStatus', 'agentSolveProblem', 'scheduleRevisit', 'askPicture', 'checkLesson'
].map(name => [name, vi.fn()])));
const page = { course_id: 'course-a', path_type: 'beginner' as const, point_source_id: 'KP-01' };
const context: AgentPageContribution = { label: '进程与线程', page };
const policy = { enabled: true, consented: true, notice: '合成知情同意', notice_version: 'v1',
  notice_sha256: 'a'.repeat(64), content_version_id: 'version-a', binding_id: 'binding-a', version_label: 'test',
  visibility_revision: 'a'.repeat(64) } as api.AgentPolicy;
const reply: api.AgentReply = { conversation_id: 'conversation-a', turn_id: 'turn-a',
  paragraphs: [{ kind: 'course', text: '合成回答：进程有独立的地址空间。', evidence_ids: ['E001'] }],
  citations: [{ id: 'E001', label: '进程概念', source: '合成教材', url: '/learn/points/KP-01', version: 'test' }],
  resources: [], suggestions: [], path_type: 'beginner', content_version_id: 'version-a', binding_id: 'binding-a', memory_status: 'updated' };
const input = { kind: "paging" as const, address: 4099, page_size: 1, page_unit: "KB" as const,
  page_table: [{ page: 4, frame: 9 }] };
const evidenceReply: api.AgentReply = { ...reply,
  citations: [{ ...reply.citations[0], excerpt: "第一条" }, { ...reply.citations[0], id: "E002" }],
  conditional_steps: ["取商", "查表"], worksheet: { kind: "paging", fields: {} },
  contrast: { contrast: "改页大小", condition: "2 KB", left: "4", right: "2", test: "偏移呢？" },
  lesson_check: { id: "check", concept: "分页", claim: "页内偏移不变" }, problem_suggestion: input,
  tool_result: { version: "os-study-tools-1", kind: "paging", input_fingerprint: "a".repeat(64), input,
    status: "computed", outcome: "translated", summary: "9219 B", facts: {}, assumptions: [],
    steps: [{ title: "页号", detail: "4" }] }
};
const modeNotice = "当前课程暂未开放该模式，已为你打开课程对话。";
let wrappers: VueWrapper[] = [];
function deferred<T>() { let resolve!: (value: T) => void;
  const promise = new Promise<T>(r => { resolve = r; }); return { promise, resolve }; }
async function setup(extra: Record<string, unknown> = {}) {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:pathMatch(.*)*', component: { template: '<div/>' } }] });
  await router.push('/learn/points/KP-01?courseId=course-a');
  const wrapper = mount(GlobalCourseAgent, { props: { accessToken: 'synthetic-a', userId: 'user-a', context, ...extra },
    attachTo: document.body, global: { plugins: [router] } });
  wrappers.push(wrapper); await flushPromises(); return { wrapper, router };
}
async function click(wrapper: VueWrapper, text: string) {
  const button = wrapper.findAll('button').find(b => b.text().includes(text));
  expect(button, text).toBeDefined(); await button!.trigger('click'); await flushPromises();
}
async function send(wrapper: VueWrapper, text = '这一步怎么理解？') {
  await wrapper.get('#global-agent-question').setValue(text); await wrapper.get('form').trigger('submit'); await flushPromises();
}
beforeEach(() => {
  localStorage.clear(); vi.resetAllMocks();
  const tails = new Map<string, Promise<unknown>>();
  Object.defineProperty(navigator, 'locks', { configurable: true, value: {
    request: <T>(key: string, callback: () => T | Promise<T>) => {
      const result = (tails.get(key) ?? Promise.resolve()).then(callback);
      tails.set(key, result.catch(() => undefined)); return result;
    }
  } });
  Object.defineProperty(Element.prototype, 'scrollIntoView', { configurable: true, value: vi.fn() });
  vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy });
  vi.mocked(api.agentAsk).mockResolvedValue(reply);
  vi.mocked(api.agentConversation).mockResolvedValue({ id: reply.conversation_id, title: '合成问题', turns: [] });
  vi.mocked(api.agentConversations).mockResolvedValue({ items: [] });
  vi.mocked(api.agentMemories).mockResolvedValue({ items: [] });
  vi.mocked(api.agentAnswerHistory).mockResolvedValue({ items: [] });
  vi.mocked(api.agentRequestStatus).mockResolvedValue({ status: 'failed' });
});
afterEach(() => { wrappers.forEach(w => w.unmount()); wrappers = []; document.body.innerHTML = ''; vi.useRealTimers(); });

describe('global companion agent', () => {
  it("launches existing modes without auto-sending or replacing a draft", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true, coach_available: true });
    const { wrapper } = await setup();
    const launch = wrapper.vm.openAgentMode;
    expect(await launch("other", "chat")).toBe(false);
    expect(wrapper.find("dialog").exists()).toBe(false);
    expect(await launch(page.course_id, "picture")).toBe(true);
    await vi.dynamicImportSettled();
    expect(wrapper.find(".vision .try").exists()).toBe(true);
    await launch(page.course_id, "work");
    await vi.dynamicImportSettled();
    expect(wrapper.find(".desk").exists()).toBe(true);
    await launch(page.course_id, "picture", { scan: false });
    await vi.dynamicImportSettled();
    expect(wrapper.find(".vision").exists()).toBe(true);
    expect(wrapper.find(".vision .try").exists()).toBe(false);
    await launch(page.course_id, "tools");
    expect(wrapper.find(".study-tools").exists()).toBe(true);
    await launch(page.course_id, "coach");
    await vi.dynamicImportSettled();
    if (studioEnabled) expect(wrapper.find(".coach").exists()).toBe(true);
    else expect(wrapper.find(".agent-composer").exists()).toBe(true);
    await launch(page.course_id, "memory");
    expect(api.agentMemories).toHaveBeenCalledOnce();
    expect(wrapper.find(".agent-memory").exists()).toBe(true);
    await launch(page.course_id, "chat", { prompt: "保留草稿" });
    await launch(page.course_id, "chat", { prompt: "新建议" });
    expect(wrapper.get("#global-agent-question").element).toHaveProperty("value", "保留草稿");
    expect(api.agentAsk).not.toHaveBeenCalled();
    expect(api.askPicture).not.toHaveBeenCalled();
    await wrapper.setProps({ suspended: true });
    expect(await launch(page.course_id, "tools")).toBe(false);
  });
  it("keeps unsaved inputs and the original scan setting when reopening the active mode", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true, coach_available: true });
    const { wrapper } = await setup();
    const launch = wrapper.vm.openAgentMode;
    for (const [mode, selector, value] of [
      ["picture", ".vision textarea", "图片问题草稿"],
      ["work", ".desk textarea[data-work]", "核对步骤草稿"],
      ["coach", ".coach .edit input", "3 4 3 5"]
    ] as const) {
      if (mode === "coach" && !studioEnabled) continue;
      await launch(page.course_id, mode, { scan: false });
      await vi.dynamicImportSettled();
      const field = wrapper.get(selector);
      await field.setValue(value);
      expect(await launch(page.course_id, mode, { scan: true })).toBe(true);
      await flushPromises();
      expect(wrapper.get(selector).element).toBe(field.element);
      expect(wrapper.get(selector).element).toHaveProperty("value", value);
      if (mode === "picture") expect(wrapper.getComponent({ name: "PictureQuestion" }).props("initialScan")).toBe(false);
    }
  });
  it.each(["consent", "formal", "policy"])("keeps all launches in chat during %s restrictions", async restriction => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, consented: restriction !== "consent",
      vision_available: restriction !== "policy", tools_available: restriction !== "policy", coach_available: true });
    const { wrapper } = await setup({ context: { ...context, page: { ...page, formal_assessment: restriction === "formal" } } });
    for (const mode of ["picture", "tools", "work", "coach", "memory", "chat"] as const) {
      expect(await wrapper.vm.openAgentMode(page.course_id, mode, { prompt: "受限" })).toBe(true);
      expect(wrapper.get(".agent-tabs [aria-current]").text()).toBe("对话");
      expect(wrapper.text()).not.toContain(modeNotice);
      expect(wrapper.find(restriction === "consent" ? ".agent-consent" : ".assessment-note").exists()).toBe(true);
    }
    expect(wrapper.get(".agent-tabs").text()).not.toContain("陪练");
    if (restriction !== "consent") expect(wrapper.get("#global-agent-question").element).toHaveProperty("value", "");
    expect(api.agentMemories).not.toHaveBeenCalled();
    expect(api.agentConsent).not.toHaveBeenCalled();
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it("rechecks availability after opening and refuses a concurrent launch", async () => {
    const { wrapper } = await setup();
    const pending = deferred<api.AgentPolicy>();
    vi.mocked(api.agentPolicy).mockReturnValueOnce(pending.promise);
    const first = wrapper.vm.openAgentMode(page.course_id, "tools");
    expect(await wrapper.vm.openAgentMode(page.course_id, "memory")).toBe(false);
    pending.resolve({ ...policy, enabled: false });
    expect(await first).toBe(false);
    expect(api.agentMemories).not.toHaveBeenCalled();
  });
  it("falls back to chat when individual capabilities are unavailable", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, vision_available: true, coach_available: false });
    const { wrapper } = await setup();
    for (const mode of ["picture", "work", "coach", "tools"] as const) {
      await wrapper.vm.openAgentMode(page.course_id, "memory");
      await wrapper.vm.openAgentMode(page.course_id, mode);
      expect(wrapper.find(".agent-composer").exists()).toBe(true);
      expect(wrapper.get(".agent-notice[role=alert] p").text()).toBe(modeNotice);
      await wrapper.vm.openAgentMode(page.course_id, "chat");
      expect(wrapper.text()).not.toContain(modeNotice);
    }
  });
  it("renders only supplied evidence and expands the first excerpt on arrival", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true });
    vi.mocked(api.agentAsk).mockResolvedValue(evidenceReply);
    const { wrapper } = await setup();
    await wrapper.vm.openAgentMode(page.course_id, "chat");
    await send(wrapper);
    expect(wrapper.findAll("[data-agent-evidence-bar] .ev-chip").map(c => c.text())).toEqual([
      "引用课程原文 2 条", "程序逐步验算", "已整理可编辑题设", "作业步骤核对", "反例变式对照", "条件推演 2 步", "随堂迁移检验"
    ]);
    expect(wrapper.findAll(".agent-sources details").map(d => (d.element as HTMLDetailsElement).open)).toEqual([true, false]);
  });
  it.each(["tools disabled", "formal assessment"])("only advertises citations and the rendered trace during %s", async restriction => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: restriction !== "tools disabled", vision_available: true });
    vi.mocked(api.agentAsk).mockResolvedValue(evidenceReply);
    const { wrapper } = await setup({ context: { ...context, page: { ...page, formal_assessment: restriction === "formal assessment" } } });
    await wrapper.vm.openAgentMode(page.course_id, "chat");
    await send(wrapper);
    await vi.dynamicImportSettled();
    expect(wrapper.findAll("[data-agent-evidence-bar] .ev-chip").map(c => c.text()))
      .toEqual(["引用课程原文 2 条", "程序逐步验算"]);
    expect(wrapper.find(".study-trace").exists()).toBe(true);
    expect(wrapper.find(".tutor-steps, .work-review, .case-pair, .lesson-probe").exists()).toBe(false);
  });
  it("omits only the worksheet chip when vision is disabled", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: false });
    vi.mocked(api.agentAsk).mockResolvedValue(evidenceReply);
    const { wrapper } = await setup();
    await wrapper.vm.openAgentMode(page.course_id, "chat");
    await send(wrapper);
    expect(wrapper.findAll("[data-agent-evidence-bar] .ev-chip").map(c => c.text())).toEqual([
      "引用课程原文 2 条", "程序逐步验算", "已整理可编辑题设", "反例变式对照", "条件推演 2 步", "随堂迁移检验"
    ]);
  });
  it.each(["binding_id", "content_version_id"] as const)("omits version-bound evidence for a different %s", async key => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true });
    vi.mocked(api.agentAsk).mockResolvedValue({ ...evidenceReply, [key]: "previous" });
    const { wrapper } = await setup();
    await wrapper.vm.openAgentMode(page.course_id, "chat");
    await send(wrapper);
    expect(wrapper.findAll("[data-agent-evidence-bar] .ev-chip").map(c => c.text()))
      .toEqual(["引用课程原文 2 条", "程序逐步验算", "已整理可编辑题设", "反例变式对照"]);
  });
  it("identifies uncited concept hints without implying any other evidence", async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, vision_available: false });
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, citations: [], conditional_steps: [] });
    const { wrapper } = await setup();
    await wrapper.vm.openAgentMode(page.course_id, "chat");
    await send(wrapper);
    expect(wrapper.findAll("[data-agent-evidence-bar] .ev-chip").map(c => c.text()))
      .toEqual(["本次未引用课程原文"]);
    expect(wrapper.find(".assessment-note").exists()).toBe(true);
    expect(wrapper.find(".agent-sources").exists()).toBe(false);
  });
  it("does not save or send explicit no-storage messages",async()=>{
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    await send(wrapper,"请勿保存这次对话。");
    expect(api.agentAsk).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain("本次未发送");
    expect(JSON.stringify(localStorage)).not.toContain("请勿保存这次对话");
  });
  it("displays the actual recipients before consent without requiring the full notice",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,consented:false,recipient_summary:"读题使用 DeepSeek 官方 API，图片使用百炼。"});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    expect(wrapper.get(".agent-consent > p").text()).toContain("DeepSeek 官方 API");
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it("sends a reading only on request and leaves the rewritten question in a draft",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,tools_available:true,interpret_available:true});
    vi.mocked(api.agentAsk).mockResolvedValue({...reply,suggestions:["我想问的是「页与页框」。低位为什么不变？"]});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    await wrapper.get("#global-agent-question").setValue("低位为什么不变？");
    expect(api.agentAsk).not.toHaveBeenCalled();
    await click(wrapper,"帮我理清题意");
    expect(vi.mocked(api.agentAsk).mock.calls[0][1]).toMatchObject({interpret_only:true,use_my_answer:false,explanation:"hint"});
    await click(wrapper,"我想问的是");
    expect((wrapper.get("#global-agent-question").element as HTMLTextAreaElement).value).toContain("页与页框");
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
  });
  it("shows the agenda only for a permitted idle course and respects a pause",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,tools_available:true,daily_plan:{
      completed:1,next_due:null,tasks:[{title:"回想",minutes:2,reason:"隔日复习",due:true,url:"/learn/points/demo?courseId=course-a"}]}});
    const {wrapper}=await setup({context:{label:"课程",page:{course_id:"course-a",path_type:"beginner"}}});
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    expect(wrapper.get("aside.today").text()).toContain("隔日复习");
    await click(wrapper,"暂停建议");
    expect(wrapper.find("aside.today").exists()).toBe(false);
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it("offers a permitted prerequisite for a confirmed practice gap without auto sending",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,tools_available:true,tutoring:{
      mode:"prerequisite",reason:"前置课也有待解决的错题。",title:"进程状态",
      url:"/learn/points/states?courseId=course-a",prompt:"请让我先判断当前进程是否还在等待设备。"}});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    expect(wrapper.get(".lesson-advice").text()).toContain("进程状态");
    await click(wrapper,"准备一个问题");
    expect((wrapper.get("#global-agent-question").element as HTMLTextAreaElement).value).toContain("等待设备");
    expect(api.agentAsk).not.toHaveBeenCalled();
    expect(wrapper.find(".lesson-advice").exists()).toBe(false);
  });
  it("suppresses advice when quiet, suspended or the student paused it",async()=>{
    const advice:api.TutoringMove={mode:"contrast",reason:"本课练习",prompt:"给我一个例子"};
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,tools_available:true,tutoring:advice});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    await click(wrapper,"暂停 24 小时");
    expect(wrapper.find(".lesson-advice").exists()).toBe(false);
    expect(api.agentAsk).not.toHaveBeenCalled();
    await wrapper.setProps({suspended:true});
    expect(wrapper.find(".lesson-advice").exists()).toBe(false);
  });
  it("preserves an unsent draft and removes the worksheet when an assessment opens",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,vision_available:true,tools_available:true});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    await wrapper.get("#global-agent-question").setValue("留着等会问");
    await click(wrapper,"核对作业");
    await vi.waitFor(()=>expect(wrapper.find(".desk textarea").exists()).toBe(true));
    await click(wrapper,"对话");
    expect((wrapper.get("#global-agent-question").element as HTMLTextAreaElement).value).toBe("留着等会问");
    await click(wrapper,"核对作业");
    await wrapper.setProps({context:{...context,page:{...page,formal_assessment:true}}});
    await flushPromises();
    expect(wrapper.find(".desk").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("核对作业");
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it("requires explicit vision permission and clears the picker when an assessment opens",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,vision_available:true,tools_available:true});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click"); await flushPromises();
    await wrapper.get("#global-agent-question").setValue("我写到哪一步出错了？");
    await click(wrapper,"拍照");
    await vi.waitFor(()=>expect(wrapper.find("form.vision").exists()).toBe(true));
    expect((wrapper.get(".vision textarea").element as HTMLTextAreaElement).value).toBe("我写到哪一步出错了？");
    window.dispatchEvent(new Event("focus"));await flushPromises();
    expect(wrapper.find("form.vision").exists()).toBe(true);
    await wrapper.setProps({context:{...context,page:{...page,formal_assessment:true}}});
    await flushPromises();
    expect(wrapper.find("form.vision").exists()).toBe(false);
    expect(wrapper.find(".picture-action").exists()).toBe(false);
    expect(api.askPicture).not.toHaveBeenCalled();
  });
  it("schedules only on opt in, independently of formal answers",async()=>{
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,vision_available:true,tools_available:true});
    vi.mocked(api.agentAsk).mockResolvedValue({...reply,lesson_check:{id:"state",concept:"进程状态",claim:"在等处理机"}});
    vi.mocked(api.checkLesson).mockResolvedValue({prior:"运行条件",correct:true,reason:"就绪",matched:false});
    vi.mocked(api.scheduleRevisit).mockResolvedValue({id:"m",due:2000000000});
    const {wrapper}=await setup();
    await wrapper.get(".agent-trigger").trigger("click");await flushPromises();
    await send(wrapper);
    await vi.waitFor(()=>expect(wrapper.find(".lesson-probe").exists()).toBe(true));
    await click(wrapper,"不成立");
    expect(wrapper.text()).toContain("先看运行条件");
    expect(api.scheduleRevisit).not.toHaveBeenCalled();
    await click(wrapper,"明天提醒");
    expect(api.scheduleRevisit).toHaveBeenCalledWith("synthetic-a",expect.objectContaining({course_id:"course-a"}),"turn-a",false);
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain("已安排");
  });
  it('only offers the matching CPU example, never sends or overwrites and detects actual page changes', async () => {
    const question = '检查时刻 2 的运行选择';
    const cpu = { label:'调度', page:{ ...page,point_source_id:'KP-03-007' }, getExampleQuestion:()=>question };
    const { wrapper, router } = await setup({context:cpu});
    router.addRoute({path:'/learn/points/:pointId',name:'knowledge-point',component:{template:'<div/>'}});
    await router.push('/learn/points/KP-03-007?courseId=course-a');
    await flushPromises();
    await click(wrapper, '课程助教');
    const draft = () => (wrapper.get('#global-agent-question').element as HTMLTextAreaElement).value;
    expect(draft()).toBe('');
    await click(wrapper, '将当前图解条件填入草稿');
    expect(draft()).toBe(question);
    expect(wrapper.find('.cpu-example-action').exists()).toBe(false);
    expect(api.agentAsk).not.toHaveBeenCalled();
    await wrapper.get('#global-agent-question').setValue('我自己写的草稿');
    await wrapper.get('button[aria-label="关闭课程助教"]').trigger('click');
    await flushPromises(); await click(wrapper,'课程助教');
    expect(wrapper.text()).not.toContain('页面上下文已更新');
    expect(draft()).toBe('我自己写的草稿');
    expect(wrapper.get('.agent-empty button').attributes()).toHaveProperty('disabled');
    await wrapper.setProps({context:{ ...cpu,page:{ ...cpu.page,formal_assessment:true } }});
    await flushPromises();
    expect(wrapper.text()).toContain('页面上下文已更新');
    await wrapper.get('#global-agent-question').setValue('');
    expect(wrapper.find('.cpu-example-action').exists()).toBe(false);
    await wrapper.setProps({context:{ ...cpu,page:{ ...cpu.page,point_source_id:'KP-03-002' } }});
    await flushPromises();
    expect(wrapper.find('.cpu-example-action').exists()).toBe(false);
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it('binds a suggested replacement problem to the lab only on demand and clears it for assessment', async () => {
    const proposed={kind:'replacement' as const,frame_count:2,algorithm:'LRU' as const,references:[4,1,4,3]};
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,coach_available:true,tools_available:true});
    vi.mocked(api.agentAsk).mockResolvedValue({...reply,problem_suggestion:proposed});
    const { wrapper }=await setup();
    await click(wrapper,'课程助教');await send(wrapper,'我想自己判断应该换出哪一页');
    expect(wrapper.find('.coach').exists()).toBe(false);
    if(studioEnabled){
      await click(wrapper,'带着这道题先预测');
      await vi.waitFor(()=>expect(wrapper.find('.coach').exists()).toBe(true));
      expect(wrapper.get('.coach .stem').text()).toContain('LRU');
      expect(wrapper.findAll('.coach .digits span').map(node=>node.text())).toEqual(['4','1','4','3']);
      expect(wrapper.find('.coach .report').exists()).toBe(false);
      await wrapper.setProps({context:{...context,page:{...page,formal_assessment:true}}});
      await flushPromises();
      expect(wrapper.find('.coach').exists()).toBe(false);
      expect(wrapper.text()).not.toContain('带着这道题先预测');
    }
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
    expect(api.agentSolveProblem).not.toHaveBeenCalled();
  });
  it('offers same-answer conditions after the explanation and waits for manual verification', async () => {
    const proposed = { kind: 'paging' as const, address: 7169, page_size: 2, page_unit: 'KB' as const, page_table: [{ page: 3, frame: 7, present: true }] };
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, problem_suggestion: proposed });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    await wrapper.findAll('label').find(label => label.text().includes('完整解析'))!.get('input').setValue(true);
    await send(wrapper, '2KB页面，地址7169B，页3在框7，请完整解答。');
    expect(vi.mocked(api.agentAsk).mock.calls[0]?.[1].explanation).toBe('full');
    expect(vi.mocked(api.agentAsk).mock.calls[0]?.[1].prepare_problem).toBeUndefined();
    const paragraph = wrapper.get('.agent-paragraph').element;
    const card = wrapper.get('.agent-prepared-problem').element;
    expect(paragraph.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(api.agentSolveProblem).not.toHaveBeenCalled();
    await wrapper.get('[data-action="check-study-problem"]').trigger('click'); await flushPromises();
    expect((wrapper.get('.study-tools input').element as HTMLInputElement).value).toBe('7169');
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
    expect(api.agentSolveProblem).not.toHaveBeenCalled();
  });

  it('turns pasted text into editable conditions and waits for student confirmation before solving', async () => {
    const proposed = { kind: 'paging' as const, address: 7169, page_size: 2, page_unit: 'KB' as const, page_table: [{ page: 3, frame: 7, present: true }] };
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, problem_suggestion: proposed });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    await wrapper.get('#global-agent-question').setValue('按字节编址，2KB页面，地址7169，页3对应页框7。');
    await wrapper.get('[data-action="prepare-study-problem"]').trigger('click'); await flushPromises();
    expect(vi.mocked(api.agentAsk).mock.calls[0]?.[1].prepare_problem).toBe(true);
    expect(api.agentSolveProblem).not.toHaveBeenCalled();
    await wrapper.get('[data-action="check-study-problem"]').trigger('click'); await flushPromises();
    expect((wrapper.get('.study-tools input').element as HTMLInputElement).value).toBe('7169');
    expect(api.agentSolveProblem).not.toHaveBeenCalled();
    await wrapper.get('.study-tools input').setValue('7170');
    await wrapper.get('.tool-form').trigger('submit'); await flushPromises();
    expect(vi.mocked(api.agentSolveProblem).mock.calls[0]?.[2]).toEqual({ ...proposed, address: 7170, page_count: null });
  });

  it('keeps the tool conditions attached to the explicit question and preserves plain chat', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    await click(wrapper, '一起推演'); await click(wrapper, '试试示例');
    const toolResult = { version: 'os-study-tools-1', kind: 'paging' as const, input_fingerprint: 'f'.repeat(64), input: { kind: 'paging' as const, address: 7169, page_size: 2, page_unit: 'KB' as const, page_count: null, page_table: [{ page: 3, frame: 7, present: true }] }, status: 'computed' as const, outcome: 'translated', summary: '物理地址为 15361 B。', facts: {}, steps: [{ title: '统一单位', detail: '2 KB = 2048 B。' }], assumptions: [] };
    vi.mocked(api.agentSolveProblem).mockResolvedValue(toolResult);
    await wrapper.get('.tool-form').trigger('submit'); await flushPromises();
    await click(wrapper, '这一步没看懂');
    expect(api.agentAsk).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain('已附分页地址换算');
    await wrapper.get('.agent-composer').trigger('submit'); await flushPromises();
    expect(vi.mocked(api.agentAsk).mock.calls[0]?.[1].tool_problem).toEqual(toolResult.input);
    expect(vi.mocked(api.agentAsk).mock.calls[0]?.[1].use_my_answer).toBe(false);
    await send(wrapper, '解释进程与线程');
    expect(vi.mocked(api.agentAsk).mock.calls[1]?.[1].tool_problem).toBeUndefined();
  });

  it('hides the tool entry during a server-reported assessment', async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.find('.assessment-note').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('一起推演');
  });

  it('explains course-wide restrictions and navigates without submitting anything', async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, vision_available: false });
    const { wrapper, router } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.get('.assessment-note').text()).toContain('未交卷');
    expect(wrapper.get('.assessment-note').text()).toContain('拍照上传');
    expect(wrapper.get('.agent-thread').element.firstElementChild).toBe(wrapper.get('.assessment-note').element);
    expect(wrapper.find('.picture-action').exists()).toBe(false);
    expect(wrapper.find('.agent-options').exists()).toBe(false);
    await wrapper.get('.assessment-note a').trigger('click'); await flushPromises();
    expect(router.currentRoute.value.fullPath).toBe('/learn/record?courseId=course-a');
    expect(wrapper.find('dialog').exists()).toBe(false);
    await click(wrapper, '课程助教');
    expect(wrapper.get('.assessment-note a').attributes('href')).toBe('/learn/history?courseId=course-a');
    expect(api.agentAsk).not.toHaveBeenCalled();
    expect(api.askPicture).not.toHaveBeenCalled();
  });

  it('notices a remote hand-in even with an empty chat and preserves a draft', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, vision_available: false });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    await wrapper.get('#global-agent-question').setValue('合成概念问题');
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true, visibility_revision: 'e'.repeat(64) });
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.find('.assessment-note').exists()).toBe(false);
    expect(wrapper.find('.picture-action').exists()).toBe(true);
    expect((wrapper.get('#global-agent-question').element as HTMLTextAreaElement).value).toBe('合成概念问题');
    expect(api.agentAsk).not.toHaveBeenCalled();
  });

  it('stays on the assessment and only restores tools on server confirmation', async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, vision_available: false });
    const { wrapper, router } = await setup({ context: { ...context, page: { ...page, formal_assessment: true } } });
    await click(wrapper, '课程助教');
    expect(wrapper.find('.assessment-note a').exists()).toBe(false);
    await click(wrapper, '返回作答');
    expect(router.currentRoute.value.path).toBe('/learn/points/KP-01');
    await wrapper.setProps({context}); await click(wrapper, '课程助教');
    expect(wrapper.find('.assessment-note').exists()).toBe(true);
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: true, vision_available: true, visibility_revision: 'c'.repeat(64) });
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.find('.assessment-note').exists()).toBe(false);
    expect(wrapper.find('.picture-action').exists()).toBe(true);
  });

  it('keeps the chosen tool and input draft across a focus authority recheck', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    await click(wrapper, '一起推演'); await click(wrapper, '试试示例');
    vi.mocked(api.agentSolveProblem).mockResolvedValue({ version: 'os-study-tools-1', kind: 'paging', input_fingerprint: 'f'.repeat(64), input: { kind: 'paging', address: 7169, page_size: 2, page_unit: 'KB', page_table: [{ page: 3, frame: 7 }] }, status: 'computed', outcome: 'translated', summary: '结果', facts: {}, steps: [{ title: '单位核对', detail: '2KB按2048B换算' }, { title: '商余核对', detail: '商3余1025' }], assumptions: [] });
    await wrapper.get('.tool-form').trigger('submit'); await flushPromises(); await click(wrapper, '下一步');
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.find('.study-tools').exists()).toBe(true);
    expect((wrapper.find('.study-tools input').element as HTMLInputElement).value).toBe('7169');
    expect(wrapper.get('.trace-step h3').text()).toBe('商余核对');
    const toolInstance = wrapper.get('.study-tools').element;
    await click(wrapper, '展开');
    expect(wrapper.get('.study-tools').element).toBe(toolInstance);
    expect(wrapper.get('.trace-step h3').text()).toBe('商余核对');
    await wrapper.setProps({ accessToken: 'synthetic-refreshed-token' }); await flushPromises();
    expect(wrapper.get('.trace-step h3').text()).toBe('商余核对');
    await click(wrapper, '收起');
    expect(wrapper.get('.trace-step h3').text()).toBe('商余核对');
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, tools_available: false, visibility_revision: 'b'.repeat(64) });
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.find('.study-tools').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('一起推演');
  });
  it('rechecks already visible answers when another device starts an assessment', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    vi.mocked(api.agentConversation).mockResolvedValue({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'assessment_restricted', response: null }
    ] });
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('原内容仍保留');
  });

  it('hides visible answers on failed authority recheck without losing the draft', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    await wrapper.get('#global-agent-question').setValue('未发送的合成草稿');
    vi.mocked(api.agentPolicy).mockRejectedValue(new ApiError(403, 'role_scope_required', {}));
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(readAgentDraft('user-a', 'course-a').text).toBe('未发送的合成草稿');
    expect(wrapper.text()).toContain('重新确认');
  });

  it('does not overlap checks and hides visible answers if a check times out', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const never = deferred<api.AgentPolicy>();
    vi.mocked(api.agentPolicy).mockReturnValue(never.promise);
    vi.mocked(api.agentPolicy).mockClear();
    await vi.advanceTimersByTimeAsync(15000);
    expect(api.agentPolicy).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('重新确认');
    await vi.advanceTimersByTimeAsync(30000);
    expect(api.agentPolicy).toHaveBeenCalledTimes(1);
  });

  it('drops visible memories after an independent-device change', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    vi.mocked(api.agentMemories).mockResolvedValue({ items: [
      { id: 'memory-a', kind: 'preference', text: '合成偏好：先讲例子', manual: false, created_at: '2026-01-01' }
    ] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await click(wrapper, '我的记忆');
    expect(wrapper.text()).toContain('合成偏好：先讲例子');
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.text()).not.toContain('合成偏好：先讲例子');
  });

  it('stops showing the answer when another device withdraws consent', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    vi.mocked(api.agentConversation).mockClear();
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, consented: false, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('启用前了解一下');
    expect(api.agentConversation).not.toHaveBeenCalled();
  });

  it('keeps the draft and clears the selected conversation when another device deletes it', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    await wrapper.get('#global-agent-question').setValue('未发送的合成草稿');
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    vi.mocked(api.agentConversation).mockRejectedValue(new ApiError(404, 'global_qa_item_not_found', {}));
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('课程或对话状态已变化');
    expect(readAgentDraft('user-a', 'course-a').text).toBe('未发送的合成草稿');
    expect(readAgentDraft('user-a', 'course-a').conversationId).toBeNull();
  });

  it('does not poll while closed or reload answers on an unchanged revision', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    vi.mocked(api.agentPolicy).mockClear(); vi.mocked(api.agentConversation).mockClear();
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(api.agentPolicy).toHaveBeenCalledTimes(1);
    expect(api.agentConversation).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    await click(wrapper, '关闭'); vi.mocked(api.agentPolicy).mockClear();
    await vi.advanceTimersByTimeAsync(45000); await flushPromises();
    expect(api.agentPolicy).not.toHaveBeenCalled();
  });

  it('ignores a late check after a page change', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const oldCheck = deferred<api.AgentPolicy>();
    vi.mocked(api.agentPolicy).mockReturnValueOnce(oldCheck.promise);
    await vi.advanceTimersByTimeAsync(15000);
    await wrapper.setProps({ context: { label: '另一页面', page: { ...page, point_source_id: 'KP-02' } } });
    await flushPromises();
    vi.mocked(api.agentConversation).mockResolvedValue({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply }
    ] });
    await send(wrapper, '新页面问题');
    oldCheck.resolve({ ...policy, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    await flushPromises();
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
  });

  it('continues checking after an earlier conversation reload hangs', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const oldRead = deferred<{ id: string; title: string; turns: api.AgentTurn[] }>();
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, visibility_revision: 'b'.repeat(64) } as api.AgentPolicy);
    vi.mocked(api.agentConversation).mockReturnValueOnce(oldRead.promise).mockResolvedValue({
      id: reply.conversation_id, title: '合成问题', turns: [
        { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply }
      ]
    });
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    vi.mocked(api.agentPolicy).mockClear();
    await vi.advanceTimersByTimeAsync(15000); await flushPromises();
    expect(api.agentPolicy).toHaveBeenCalledTimes(1);
  });

  it('does not re-expose cached memories when the panel is reopened before rechecking', async () => {
    vi.mocked(api.agentMemories).mockResolvedValue({ items: [
      { id: 'memory-a', kind: 'preference', text: '合成偏好：先讲例子', manual: false, created_at: '2026-01-01' }
    ] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await click(wrapper, '我的记忆');
    expect(wrapper.text()).toContain('合成偏好：先讲例子');
    await click(wrapper, '关闭');
    const blocked = deferred<api.AgentPolicy>();
    vi.mocked(api.agentPolicy).mockReturnValueOnce(blocked.promise); vi.mocked(api.agentPolicy).mockClear();
    await click(wrapper, '课程助教');
    expect(wrapper.text()).not.toContain('合成偏好：先讲例子');
    expect(api.agentPolicy).toHaveBeenCalledTimes(1);
  });

  it('fails closed if the server does not provide a visibility revision', async () => {
    const { visibility_revision: _revision, ...oldPolicy } = policy as api.AgentPolicy & { visibility_revision: string };
    vi.mocked(api.agentPolicy).mockResolvedValue(oldPolicy as api.AgentPolicy);
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.find('#global-agent-question').exists()).toBe(false);
    expect(wrapper.text()).toContain('重新确认');
  });

  it('uses the explicit R16 response only on the pinned release, with fresh history and no tools', async () => {
    vi.useFakeTimers();
    vi.stubEnv('VITE_OS_API_CONTRACT','production-r16');
    try {
      const {visibility_revision: _, ...base}=policy;
      const legacy={...base,notice_version:'global-course-agent-v1',
        content_version_id:'11111111-1111-4111-8111-111111111111',binding_id:'22222222-2222-4222-8222-222222222222',
        notice_sha256:'233facce3bbce2fb60bd599744864a6e29c1d9f89f94af899ba0ebd0778646f5'};
      vi.mocked(api.agentPolicy).mockResolvedValue(legacy);
      const {wrapper}=await setup(); await click(wrapper,'课程助教');
      expect(wrapper.find('#global-agent-question').exists()).toBe(true);
      expect(wrapper.text()).not.toContain('一起推演');
      expect(wrapper.find('[data-action="prepare-study-problem"]').exists()).toBe(false);
      vi.mocked(api.agentMemories).mockResolvedValueOnce({items:[{id:'one',kind:'preference',text:'先举例再讲原理',manual:true,created_at:'2026-12-13T00:00:00Z'}]});
      await click(wrapper,'我的记忆');
      expect(wrapper.text()).toContain('先举例再讲原理');
      await vi.advanceTimersByTimeAsync(15000);await flushPromises();
      expect(wrapper.text()).not.toContain('先举例再讲原理');
      expect(api.agentAsk).not.toHaveBeenCalled();
      await click(wrapper,'关闭');
      vi.mocked(api.agentPolicy).mockResolvedValue({...legacy,notice_sha256:'0'.repeat(64)});
      await click(wrapper,'课程助教');
      expect(wrapper.find('#global-agent-question').exists()).toBe(false);
    } finally {vi.unstubAllEnvs();vi.useRealTimers();}
  });

  it('hides saved answers until every pending assessment for this student is resolved', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const scope: AssessmentScope = { userId: 'user-a', courseId: 'course-a', versionId: 'version-a',
      stageId: 'stage-a', pathType: 'beginner', mode: 'stage' };
    let first = await reserveAssessment(scope, assessmentSnapshot(scope));
    first = await assessmentSession(first, async () => 'session-a');
    const otherScope = { ...scope, stageId: 'stage-b' };
    let second = await reserveAssessment(otherScope, assessmentSnapshot(otherScope));
    second = await assessmentSession(second, async () => 'session-b');
    await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('恢复或开始本次测评');
    await resolveAssessment(first, 'attempt-a'); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('恢复或开始本次测评');
    await resolveAssessment(second, 'attempt-b'); await flushPromises();
    expect(api.agentPolicy).toHaveBeenCalled();
  });

  it('offers recovery after reload without fetching the old conversation first', async () => {
    const scope: AssessmentScope = { userId: 'user-a', courseId: 'course-a', versionId: 'version-a',
      stageId: 'stage-a', pathType: 'beginner', mode: 'stage' };
    await reserveAssessment(scope, assessmentSnapshot(scope));
    const { wrapper, router } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.text()).toContain('上次点击“开始测评”后中断');
    expect(api.agentConversation).not.toHaveBeenCalled();
    await click(wrapper, '恢复或开始本次测评');
    expect(router.currentRoute.value.path).toBe('/learn/practice/stage-a');
  });

  it('does not leave a stale interrupted warning when a closed assistant sees a fenced rejection', async () => {
    const { wrapper } = await setup();
    const scope: AssessmentScope = { userId: 'user-a', courseId: 'course-a', versionId: 'version-a',
      stageId: 'stage-a', pathType: 'beginner', mode: 'stage' };
    let intent = await reserveAssessment(scope, assessmentSnapshot(scope));
    intent = await assessmentSession(intent, async () => 'session-a');
    await cancelAssessment(intent, 'insufficient_no_repeat_pool');
    await click(wrapper, '课程助教');
    expect(wrapper.text()).not.toContain('上次点击“开始测评”后中断');
    expect(wrapper.text()).not.toContain('恢复或开始本次测评');
  });
  it('renders a saved step grid while keeping composer choices and source controls available', async () => {
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, paragraphs: [
      { kind: 'supplement', text: '序号 | 访问页 | 缺页\n0 | - | 0\n1 | 1 | 1', evidence_ids: [] },
      ...reply.paragraphs
    ] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.findAll('.agent-paragraph table')).toHaveLength(1);
    expect(wrapper.findAll('.agent-paragraph tbody tr')).toHaveLength(2);
    expect(wrapper.get('.agent-compose-entry button').text()).toBe('发送');
    expect(wrapper.findAll('.agent-options input')).toHaveLength(2);
    expect(wrapper.get('#global-agent-question').attributes('aria-describedby')).toBe('agent-draft-count');
    expect(wrapper.get('.agent-citation-refs button').text()).toBe('[1]');
  });
  it('maps each paragraph to its own numbered source and opens the exact excerpt', async () => {
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply,
      paragraphs: [
        { kind: 'course', text: '第二份资料的解读。', evidence_ids: ['E002'] },
        { kind: 'supplement', text: '自行计算的示例。', evidence_ids: [] },
        { kind: 'course', text: '第一份资料的解读。', evidence_ids: ['E001'] }
      ],
      citations: [
        { ...reply.citations[0], excerpt: '第一份原文。' },
        { ...reply.citations[0], id: 'E002', label: '第二资料', excerpt: '第二份原文。' }
      ] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const parts = wrapper.findAll('.agent-paragraph');
    expect(parts[0].get('.agent-citation-refs button').text()).toBe('[2]');
    expect(parts[1].find('.agent-citation-refs').exists()).toBe(false);
    expect(parts[2].get('.agent-citation-refs button').text()).toBe('[1]');
    const ref = parts[0].get('button'); await ref.trigger('click');
    const target = document.getElementById(ref.attributes('aria-controls')!) as HTMLDetailsElement;
    expect(target.open).toBe(true);
    expect(target.querySelector('blockquote')?.textContent).toBe('第二份原文。');
    expect(document.activeElement).toBe(target.querySelector('summary'));
    expect(wrapper.findAll('.agent-sources details').filter(d => (d.element as HTMLDetailsElement).open)).toHaveLength(1);
    expect(wrapper.text()).toContain('引用关联不代表逐句正确性已验证');
  });
  it('does not mix identically numbered sources from different turns', async () => {
    vi.mocked(api.agentAsk)
      .mockResolvedValueOnce({ ...reply, citations: [{ ...reply.citations[0], excerpt: '第一轮原文。' }] })
      .mockResolvedValueOnce({ ...reply, turn_id: 'turn-b', citations: [{ ...reply.citations[0], excerpt: '第二轮原文。' }] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper, '第一问'); await send(wrapper, '第二问');
    const refs = wrapper.findAll('.agent-citation-refs button');
    expect(refs).toHaveLength(2);
    expect(refs[0].attributes('aria-controls')).not.toBe(refs[1].attributes('aria-controls'));
    await refs[1].trigger('click');
    const open = wrapper.findAll('.agent-sources details').filter(d => (d.element as HTMLDetailsElement).open);
    expect(open).toHaveLength(1); expect(open[0].text()).toContain('第二轮原文。');
  });
  it('keeps old answers readable without fabricating an old excerpt from current content', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    await wrapper.get('.agent-citation-refs button').trigger('click');
    expect(wrapper.text()).toContain('这条回答当前不提供原文摘录');
    expect(wrapper.find('blockquote').exists()).toBe(false);
  });
  it('renders source excerpts as text without running markup or creating arbitrary links', async () => {
    const excerpt = '<script>window.fixtureAttack=1</script><a href="https://evil.invalid">伪链接</a>';
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, citations: [{ ...reply.citations[0], excerpt }] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.get('blockquote').text()).toBe(excerpt);
    expect(wrapper.get('blockquote').find('script').exists()).toBe(false);
    expect(wrapper.get('blockquote').find('a').exists()).toBe(false);
  });
  it('sends current page but never reads an answer without the explicit switch', async () => {
    const getSharedAnswer = vi.fn(() => 'PRIVATE_ANSWER_SENTINEL');
    const { wrapper } = await setup({ context: { ...context, getSharedAnswer } });
    await click(wrapper, '课程助教'); await send(wrapper);
    expect(getSharedAnswer).not.toHaveBeenCalled();
    expect(api.agentAsk).toHaveBeenCalledWith('synthetic-a', expect.objectContaining({
      page: expect.objectContaining(page), use_my_answer: false, shared_answer: null, history_attempt_ids: []
    }), expect.stringMatching(/^gqa:/), expect.any(AbortSignal));
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
  });
  it('restores a transient-failure draft on reload and retries the identical request', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('temporary transport failure'));
    const first = (await setup()).wrapper; await click(first, '课程助教'); await send(first);
    const sent = vi.mocked(api.agentAsk).mock.calls[0];
    expect(first.text()).toContain('草稿已保留');
    first.unmount(); wrappers = [];
    const second = (await setup()).wrapper; await click(second, '课程助教');
    expect((second.get('textarea').element as HTMLTextAreaElement).value).toBe('这一步怎么理解？');
    await click(second, '重试刚才的问题');
    expect(vi.mocked(api.agentAsk).mock.calls[1].slice(0, 3)).toEqual(sent.slice(0, 3));
    expect(readAgentDraft('user-a', 'course-a').text).toBe('');
  });
  it('reads the opted-in draft at send time and caches only a response receipt', async () => {
    const getSharedAnswer = vi.fn(() => 'PRIVATE_ANSWER_SENTINEL');
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('temporary'));
    const { wrapper } = await setup({ context: { ...context, getSharedAnswer } });
    await click(wrapper, '课程助教');
    await wrapper.get('input[type=checkbox]').setValue(true);
    expect(getSharedAnswer).not.toHaveBeenCalled();
    await send(wrapper);
    expect(getSharedAnswer).toHaveBeenCalledOnce();
    expect(vi.mocked(api.agentAsk).mock.calls[0][1].shared_answer).toBe('PRIVATE_ANSWER_SENTINEL');
    const cached = readAgentDraft('user-a', 'course-a');
    expect(cached.pending).toBeUndefined(); expect(cached.receipt?.id).toMatch(/^gqa:/);
    expect(JSON.stringify(localStorage)).not.toContain('PRIVATE_ANSWER_SENTINEL');
  });
  it('keeps a slow first request alive across the consent revision refresh',async()=>{
    vi.useFakeTimers({toFake:['setTimeout','clearTimeout','setInterval','clearInterval']});
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,consented:false});
    const {wrapper}=await setup();await click(wrapper,"课程助教");
    vi.mocked(api.agentPolicy).mockResolvedValue({...policy,consented:true,visibility_revision:"b".repeat(64)});
    await click(wrapper,"开启个人AI助教");
    const pending=deferred<api.AgentReply>();
    vi.mocked(api.agentAsk).mockReturnValueOnce(pending.promise);
    await send(wrapper);
    await vi.advanceTimersByTimeAsync(15100);await flushPromises();
    expect(api.agentRequestStatus).not.toHaveBeenCalled();
    pending.resolve(reply);await flushPromises();
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    expect(api.agentAsk).toHaveBeenCalledOnce();
  });
  it('recovers an unfinished turn by polling only the receipt and stops on completion',async()=>{
    vi.useFakeTimers({toFake:['setTimeout','clearTimeout','setInterval','clearInterval']});
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('connection lost'));
    const first=(await setup()).wrapper;await click(first,'课程助教');await send(first);
    first.unmount();wrappers=[];
    const turn={id:reply.turn_id,question:"这一步怎么理解？",status:"completed",response:reply};
    vi.mocked(api.agentRequestStatus).mockResolvedValueOnce({status:"processing"})
      .mockResolvedValueOnce({status:"completed",conversation_id:reply.conversation_id,turn});
    const second=(await setup()).wrapper;await click(second,"课程助教");
    expect(second.text()).toContain("完成后会自动显示");
    await vi.advanceTimersByTimeAsync(3000);await flushPromises();
    expect(second.text()).toContain(reply.paragraphs[0].text);
    await vi.advanceTimersByTimeAsync(10000);
    expect(api.agentRequestStatus).toHaveBeenCalledTimes(2);
    expect(api.agentAsk).toHaveBeenCalledOnce();
  });
  it('recovers a completed answer after refresh without re-sending personal work', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('lost response'));
    const first = (await setup()).wrapper; await click(first, '课程助教'); await send(first);
    first.unmount(); wrappers = [];
    const turn = { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply };
    vi.mocked(api.agentRequestStatus).mockResolvedValue({ status: 'completed', conversation_id: reply.conversation_id, turn });
    vi.mocked(api.agentConversation).mockResolvedValue({ id: reply.conversation_id, title: '恢复', turns: [turn] });
    const second = (await setup()).wrapper; await click(second, '课程助教');
    expect(second.text()).toContain(reply.paragraphs[0].text); expect(api.agentAsk).toHaveBeenCalledOnce();
    expect(readAgentDraft('user-a', 'course-a').receipt).toBeUndefined();
  });
  it('temporarily hides pre-assessment history and restores it after leaving', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    const saved = { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply };
    vi.mocked(api.agentConversation).mockResolvedValueOnce({ id: reply.conversation_id, title: '合成问题',
      turns: [{ ...saved, status: 'assessment_restricted', response: null }] });
    await wrapper.setProps({ context: { ...context, page: { ...page, formal_assessment: true } } });
    await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('原内容仍保留');
    expect(wrapper.text()).not.toContain('这次回答未完成');
    vi.mocked(api.agentConversation).mockResolvedValueOnce({ id: reply.conversation_id, title: '合成问题', turns: [saved] });
    await wrapper.setProps({ context }); await flushPromises();
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
  });
  it('keeps a recovery receipt while its answer is temporarily restricted', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('lost response'));
    const first = (await setup()).wrapper; await click(first, '课程助教'); await send(first);
    first.unmount(); wrappers = [];
    vi.mocked(api.agentRequestStatus).mockResolvedValue({ status: 'assessment_restricted',
      conversation_id: reply.conversation_id,
      turn: { id: reply.turn_id, question: '这一步怎么理解？', status: 'assessment_restricted', response: null } });
    const second = (await setup()).wrapper; await click(second, '课程助教');
    expect(second.text()).toContain('原内容仍保留');
    expect(readAgentDraft('user-a', 'course-a').receipt).toBeDefined();
  });
  it('clears already-rendered history while rechecking a newly started assessment', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    const pending = deferred<{ id: string; title: string; turns: api.AgentTurn[] }>();
    vi.mocked(api.agentConversation).mockReturnValueOnce(pending.promise);
    window.dispatchEvent(new Event('os-agent:assessment-started'));
    await wrapper.vm.$nextTick();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    pending.resolve({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'assessment_restricted', response: null }
    ] });
    await flushPromises();
    expect(wrapper.text()).toContain('原内容仍保留');
  });
  it('clears history on backgrounding and reloads it on returning', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const visibility = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    document.dispatchEvent(new Event('visibilitychange')); await wrapper.vm.$nextTick();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    vi.mocked(api.agentConversation).mockResolvedValueOnce({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'assessment_restricted', response: null }
    ] });
    visibility.mockReturnValue('visible'); document.dispatchEvent(new Event('visibilitychange'));
    await flushPromises(); expect(wrapper.text()).toContain('原内容仍保留');
  });
  it('reads an interrupted answer only after the focus authority check and never regenerates it', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    const answer = deferred<api.AgentReply>();
    vi.mocked(api.agentAsk).mockReturnValueOnce(answer.promise);
    await wrapper.get('#global-agent-question').setValue('这一步怎么理解？');
    await click(wrapper, '发送');
    const checked = deferred<api.AgentPolicy>();
    vi.mocked(api.agentPolicy).mockReturnValueOnce(checked.promise);
    vi.mocked(api.agentRequestStatus).mockResolvedValueOnce({ status:'completed',
      conversation_id:reply.conversation_id,
      turn:{ id:reply.turn_id, question:'这一步怎么理解？', status:'completed', response:reply } });
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(api.agentRequestStatus).not.toHaveBeenCalled();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    checked.resolve({ ...policy }); await flushPromises();
    expect(api.agentRequestStatus).toHaveBeenCalledTimes(1);
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
    answer.resolve(reply); await flushPromises();
    expect(wrapper.findAll('.agent-turn')).toHaveLength(1);
  });
  it('does not automatically read an interrupted answer when focus authorization fails', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    const answer = deferred<api.AgentReply>();
    vi.mocked(api.agentAsk).mockReturnValueOnce(answer.promise);
    await wrapper.get('#global-agent-question').setValue('这一步怎么理解？');
    await click(wrapper, '发送');
    vi.mocked(api.agentPolicy).mockRejectedValueOnce(new ApiError(403, 'pilot_consent_withdrawn', {}));
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(api.agentRequestStatus).not.toHaveBeenCalled();
    answer.resolve(reply); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(api.agentAsk).toHaveBeenCalledTimes(1);
  });
  it('discards an older history response after an assessment event while closed', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    await wrapper.get('button[aria-label="关闭课程助教"]').trigger('click'); await flushPromises();
    const oldRead = deferred<{ id: string; title: string; turns: api.AgentTurn[] }>();
    vi.mocked(api.agentConversation).mockReturnValueOnce(oldRead.promise);
    await click(wrapper, '课程助教');
    await wrapper.get('button[aria-label="关闭课程助教"]').trigger('click'); await flushPromises();
    window.dispatchEvent(new Event('os-agent:assessment-started'));
    vi.mocked(api.agentConversation).mockResolvedValueOnce({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'assessment_restricted', response: null }
    ] });
    await click(wrapper, '课程助教');
    expect(wrapper.text()).toContain('原内容仍保留');
    oldRead.resolve({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply }
    ] });
    await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('原内容仍保留');
  });
  it('keeps old history hidden when the assessment request has an uncertain outcome', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    window.dispatchEvent(new Event('os-agent:assessment-pending')); await wrapper.vm.$nextTick();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    window.dispatchEvent(new Event('os-agent:assessment-uncertain')); await wrapper.vm.$nextTick();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(wrapper.text()).toContain('请重新确认当前上下文');
  });
  it.each(['历史对话', '我的记忆'])('keeps the recheck available when opening %s during an uncertain assessment', async target => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    window.dispatchEvent(new Event('os-agent:assessment-pending')); await wrapper.vm.$nextTick();
    window.dispatchEvent(new Event('os-agent:assessment-uncertain')); await wrapper.vm.$nextTick();
    await click(wrapper, target);
    expect(wrapper.text()).toContain('请重新确认当前上下文');
    expect(wrapper.findAll('button').some(button => button.text() === '重新确认状态')).toBe(true);
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
  });
  it('does not discard the recovery receipt by starting a new chat during an uncertain assessment', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('lost response'));
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const original = readAgentDraft('user-a', 'course-a');
    expect(original.receipt).toBeDefined();
    window.dispatchEvent(new Event('os-agent:assessment-pending')); await wrapper.vm.$nextTick();
    window.dispatchEvent(new Event('os-agent:assessment-uncertain')); await wrapper.vm.$nextTick();
    const button = wrapper.findAll('button').find(item => item.text() === '新对话');
    expect(button?.attributes('disabled')).toBeDefined();
    await button!.trigger('click');
    expect(readAgentDraft('user-a', 'course-a').receipt).toEqual(original.receipt);
  });
  it('waits for an explicit recheck if the initiating tab disappears', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    vi.mocked(api.agentConversation).mockResolvedValueOnce({ id: reply.conversation_id, title: '合成问题', turns: [
      { id: reply.turn_id, question: '这一步怎么理解？', status: 'completed', response: reply }
    ] });
    window.dispatchEvent(new Event('os-agent:assessment-pending')); await wrapper.vm.$nextTick();
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    await click(wrapper, '重新确认状态');
    expect(wrapper.text()).toContain(reply.paragraphs[0].text);
  });
  it('does not erase a newer question when an older response arrives', async () => {
    const pending = deferred<api.AgentReply>(); vi.mocked(api.agentAsk).mockReturnValue(pending.promise);
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper, '第一个问题');
    await wrapper.get('textarea').setValue('第二个问题'); pending.resolve(reply); await flushPromises();
    expect((wrapper.get('textarea').element as HTMLTextAreaElement).value).toBe('第二个问题');
  });
  it('keeps a previous request context on retry after navigation', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('temporary'));
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    const original = vi.mocked(api.agentAsk).mock.calls[0];
    await wrapper.setProps({ context: { label: '银行家', page: { ...page, path_type: 'final_review', school_topic: 'problem:banker' } } });
    await flushPromises(); await click(wrapper, '重试刚才的问题');
    expect(vi.mocked(api.agentAsk).mock.calls[1].slice(0, 3)).toEqual(original.slice(0, 3));
  });
  it('discards a late answer after account change and keeps drafts separated', async () => {
    const pending = deferred<api.AgentReply>(); vi.mocked(api.agentAsk).mockReturnValue(pending.promise);
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper, '账号A问题');
    await wrapper.setProps({ userId: 'user-b', accessToken: 'synthetic-b' }); await flushPromises();
    pending.resolve(reply); await flushPromises();
    expect(wrapper.text()).not.toContain(reply.paragraphs[0].text);
    expect(readAgentDraft('user-a', 'course-a').text).toBe('账号A问题');
    expect((wrapper.get('textarea').element as HTMLTextAreaElement).value).toBe('');
  });
  it('suspends requests while session recovery retains the draft', async () => {
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await wrapper.get('textarea').setValue('保留这段问题');
    await wrapper.setProps({ suspended: true }); await wrapper.get('form').trigger('submit');
    expect(api.agentAsk).not.toHaveBeenCalled(); expect(readAgentDraft('user-a', 'course-a').text).toBe('保留这段问题');
  });
  it('shows new consent before any model action and allows saved-memory management while off', async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, consented: false });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.text()).toContain('合成知情同意'); expect(wrapper.find('form').exists()).toBe(false);
    expect(wrapper.find('.agent-full-notice').attributes('open')).toBeUndefined();
    await click(wrapper, '我的记忆'); expect(api.agentMemories).toHaveBeenCalledOnce(); expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it('allows a stateless calculation before personal AI is enabled and retains it after a focus check', async () => {
    vi.mocked(api.agentPolicy).mockResolvedValue({ ...policy, consented: false, tools_available: true });
    vi.mocked(api.agentSolveProblem).mockResolvedValue({ version: 'os-study-tools-1', kind: 'paging',
      input_fingerprint: 'f'.repeat(64), input: { kind: 'paging', address: 7169, page_size: 2, page_unit: 'KB', page_table: [{page:3,frame:7}] },
      status: 'computed', outcome: 'translated', summary: '结果', facts: {},
      steps: [{title:'单位',detail:'2048 B'}, {title:'商余',detail:'页3，偏移1025 B'}], assumptions: [] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教');
    expect(wrapper.find('.agent-composer').exists()).toBe(false);
    await click(wrapper, '一起推演'); await click(wrapper, '试试示例');
    await wrapper.get('.tool-form').trigger('submit'); await flushPromises(); await click(wrapper, '下一步');
    window.dispatchEvent(new Event('focus')); await flushPromises();
    expect(wrapper.find('.study-tools').exists()).toBe(true);
    expect(wrapper.text()).toContain('页3，偏移1025 B');
    expect(api.agentConsent).not.toHaveBeenCalled(); expect(api.agentAsk).not.toHaveBeenCalled();
    await click(wrapper, '这一步没看懂');
    expect(wrapper.find('.agent-consent').exists()).toBe(true);
    expect(wrapper.find('.agent-composer').exists()).toBe(false);
    expect(api.agentAsk).not.toHaveBeenCalled();
  });
  it('hides the entry when the server has not enabled this account', async () => {
    vi.mocked(api.agentPolicy).mockRejectedValue(new ApiError(404, 'global_qa_not_enabled', {}));
    const { wrapper } = await setup(); expect(wrapper.find('button').exists()).toBe(false);
  });
  it('cannot retry an old shared answer after switching sharing off', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('temporary'));
    const { wrapper } = await setup({ context: { ...context, getSharedAnswer: () => 'PRIVATE_SHARED_ANSWER' } });
    await click(wrapper, '课程助教'); await wrapper.get('input[type=checkbox]').setValue(true); await send(wrapper);
    await wrapper.get('input[type=checkbox]').setValue(false); await flushPromises();
    expect(wrapper.findAll('button').some(b => b.text().includes('重试刚才的问题'))).toBe(false);
    await send(wrapper);
    expect(vi.mocked(api.agentAsk).mock.calls[1][1].use_my_answer).toBe(false);
    expect(JSON.stringify(vi.mocked(api.agentAsk).mock.calls[1][1])).not.toContain('PRIVATE_SHARED_ANSWER');
  });
  it('invalidates a shared retry when navigation resets sharing', async () => {
    vi.mocked(api.agentAsk).mockRejectedValueOnce(new Error('temporary'));
    const { wrapper } = await setup({ context: { ...context, getSharedAnswer: () => 'PRIVATE_SHARED_ANSWER' } });
    await click(wrapper, '课程助教'); await wrapper.get('input[type=checkbox]').setValue(true); await send(wrapper);
    await wrapper.setProps({ context: { label: '下一课', page: { ...page, point_source_id: 'KP-02' } } }); await flushPromises();
    expect(wrapper.findAll('button').some(b => b.text().includes('重试刚才的问题'))).toBe(false);
  });
  it('never renders untrusted citation URLs as links or answer markup as HTML', async () => {
    vi.mocked(api.agentAsk).mockResolvedValue({ ...reply, paragraphs: [{ kind: 'supplement', text: '<script>alert(1)</script>', evidence_ids: [] }],
      citations: [{ ...reply.citations[0], url: 'https://evil.invalid/' }], resources: [{ id: 'x', title: 'unsafe', url: 'javascript:alert(1)', kind: 'lesson' }] });
    const { wrapper } = await setup(); await click(wrapper, '课程助教'); await send(wrapper);
    expect(wrapper.find('script').exists()).toBe(false); expect(wrapper.find('a').exists()).toBe(false);
  });
});
