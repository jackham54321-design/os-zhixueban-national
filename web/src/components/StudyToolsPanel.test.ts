import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { agentSolveProblem } from "../courseAgentApi";
import type { StudyToolResult } from "../studyTools";
import StudyToolsPanel from "./StudyToolsPanel.vue";

vi.mock("../courseAgentApi", () => ({ agentSolveProblem: vi.fn() }));
const page = { course_id: "synthetic-course", path_type: "beginner" as const };
const result: StudyToolResult = {
  version: "os-study-tools-1", kind: "paging", input_fingerprint: "a".repeat(64),
  input: { kind: "paging", address: 7169, page_size: 2, page_unit: "KB", page_count: null, page_table: [{ page: 3, frame: 7, present: true }] },
  status: "computed", outcome: "translated", summary: "物理地址为 15361 B。", facts: {},
  steps: [{ title: "统一单位", detail: "2 KB = 2048 B。" }, { title: "分出页号和偏移", detail: "7169 ÷ 2048 = 3 余 1025。", values: { page: 3, offset: 1025 } }],
  assumptions: ["按字节编址。"]
};
let wrappers: VueWrapper[] = [];
function setup(owner = "student-a") {
  const wrapper = mount(StudyToolsPanel, { props: { accessToken: "synthetic-token", page, owner } });
  wrappers.push(wrapper); return wrapper;
}
async function click(wrapper: VueWrapper, text: string) {
  const button = wrapper.findAll("button").find(item => item.text().includes(text));
  expect(button).toBeDefined(); await button!.trigger("click"); await flushPromises();
}
beforeEach(() => { sessionStorage.clear(); vi.resetAllMocks(); vi.mocked(agentSolveProblem).mockResolvedValue(result); });
afterEach(() => { wrappers.forEach(wrapper => wrapper.unmount()); wrappers = []; });

describe("course study tools", () => {
  it("keeps incomplete input out of computation and never records an incorrect attempt", async () => {
    const wrapper = setup();
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(agentSolveProblem).not.toHaveBeenCalled();
    expect(wrapper.get('[role="alert"]').text()).toContain("请完整填写逻辑地址");
    expect(wrapper.text()).not.toContain("答错");
  });
  it("uses confirmed conditions, reveals one step at a time, and prepares a question without sending it", async () => {
    const wrapper = setup(); await click(wrapper, "试试示例");
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(agentSolveProblem).toHaveBeenCalledWith("synthetic-token", page, result.input, expect.any(AbortSignal));
    expect(wrapper.get('.trace-step h3').text()).toBe("统一单位");
    await click(wrapper, "下一步");
    expect(wrapper.get('.trace-step h3').text()).toBe("分出页号和偏移");
    await click(wrapper, "这一步没看懂");
    expect(wrapper.emitted("ask")?.[0]?.[0]).toEqual(result.input);
    expect(wrapper.emitted("ask")?.[0]?.[1]).toContain("第 2 步");
  });
  it("invalidates previous results when a condition changes, including an in-flight response", async () => {
    let finish!: (value: StudyToolResult) => void;
    vi.mocked(agentSolveProblem).mockImplementation(() => new Promise(resolve => { finish = resolve; }));
    const wrapper = setup(); await click(wrapper, "试试示例");
    await wrapper.get("form").trigger("submit");
    await wrapper.findAll('input')[0]!.setValue("8193");
    finish(result); await flushPromises();
    expect(wrapper.find('.study-trace').exists()).toBe(false);
    expect((wrapper.findAll('input')[0]!.element as HTMLInputElement).value).toBe("8193");
  });
  it("preserves conditions on a server refusal and separates drafts by owner", async () => {
    vi.mocked(agentSolveProblem).mockRejectedValue(new ApiError(403, "global_qa_assessment_hints_only", {}));
    const wrapper = setup(); await click(wrapper, "试试示例");
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(wrapper.get('[role="alert"]').text()).toContain("先独立作答");
    wrapper.unmount(); wrappers = [];
    const restored = setup();
    expect((restored.findAll('input')[0]!.element as HTMLInputElement).value).toBe("7169");
    restored.unmount(); wrappers = [];
    const other = setup("student-b");
    expect((other.findAll('input')[0]!.element as HTMLInputElement).value).toBe("");
  });
  it("parses resource vectors and rejects dimensions before sending", async () => {
    const wrapper = setup(); await wrapper.get('select').setValue("banker");
    await click(wrapper, "试试示例");
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(vi.mocked(agentSolveProblem).mock.calls[0]?.[2]).toEqual({ kind: "banker", available: [1], processes: [{ name: "P0", allocation: [1], maximum: [3] }, { name: "P1", allocation: [1], maximum: [2] }], request: null });
    vi.mocked(agentSolveProblem).mockClear();
    await wrapper.findAll('input')[0]!.setValue("1 2");
    await wrapper.get("form").trigger("submit"); await flushPromises();
    expect(agentSolveProblem).not.toHaveBeenCalled();
    expect(wrapper.get('[role="alert"]').text()).toContain("个数要和 Available 相同");
  });
  it("keeps the school's memory capacity and frame count as givens instead of asking the model to derive page size", async () => {
    const wrapper = setup(); await wrapper.get('input').setValue('8401');
    await wrapper.get('input[type="checkbox"]').setValue(true);
    await wrapper.get('.size-input input').setValue('128');
    const frames = wrapper.findAll('label').find(label => label.text() === '物理页框数');
    await frames!.get('input').setValue('32');
    await wrapper.get('[aria-label="第 1 行页号"]').setValue('2');
    await wrapper.get('[aria-label="第 1 行页框号"]').setValue('17');
    await wrapper.get('form').trigger('submit'); await flushPromises();
    expect(vi.mocked(agentSolveProblem).mock.calls[0]?.[2]).toEqual({ kind: 'paging', address: 8401,
      page_size: null, page_unit: 'KB', memory_size: 128, memory_unit: 'KB', frame_count: 32,
      page_count: null, page_table: [{ page: 2, frame: 17, present: true }] });
  });
});
