import { flushPromises, mount } from "@vue/test-utils";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { readKnowledgePointQaMemory } from "../api";
import QaMemoryDetails from "./QaMemoryDetails.vue";

vi.mock("../api", () => ({ readKnowledgePointQaMemory: vi.fn() }));
const props = {
  interactionId: "memory-1", accessToken: "fixture-token", courseId: "course-1",
  contentVersionId: "version-1", pathType: "beginner" as const
};
const response = {
  request_id: "qa:fixture", result: "answered" as const,
  answer: "**完整回答**\n\n" + "较长讲解。".repeat(60) + "这是末尾。",
  boundary_message: null, clarification_prompt: null, redirect_target: null,
  citations: [], content_version_id: "version-1"
};
async function open(wrapper: ReturnType<typeof mount>) {
  (wrapper.get("details").element as HTMLDetailsElement).open = true;
  await wrapper.get("details").trigger("toggle");
  await flushPromises();
}

describe("QaMemoryDetails", () => {
  beforeEach(() => vi.mocked(readKnowledgePointQaMemory).mockReset());
  it("loads only on demand and preserves the complete answer without regeneration", async () => {
    vi.mocked(readKnowledgePointQaMemory).mockResolvedValue(response);
    const wrapper = mount(QaMemoryDetails, { props });
    expect(readKnowledgePointQaMemory).not.toHaveBeenCalled();
    await open(wrapper);
    expect(readKnowledgePointQaMemory).toHaveBeenCalledExactlyOnceWith(
      props.accessToken, props.interactionId, props.courseId, props.contentVersionId, props.pathType
    );
    expect(wrapper.get("strong").text()).toBe("完整回答");
    expect(wrapper.text()).toContain("这是末尾。");
    await wrapper.get("details").trigger("toggle");
    expect(readKnowledgePointQaMemory).toHaveBeenCalledTimes(1);
  });
  it("retries a failed read without submitting a new question", async () => {
    vi.mocked(readKnowledgePointQaMemory).mockRejectedValueOnce(new Error("offline"));
    vi.mocked(readKnowledgePointQaMemory).mockResolvedValueOnce(response);
    const wrapper = mount(QaMemoryDetails, { props });
    await open(wrapper);
    expect(wrapper.find('[role="alert"]').exists()).toBe(true);
    await wrapper.get("button").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("这是末尾。");
  });
  it("discards a late response after identity or course changes", async () => {
    let resolve!: (value: typeof response) => void;
    vi.mocked(readKnowledgePointQaMemory).mockReturnValue(new Promise((r) => { resolve = r; }));
    const wrapper = mount(QaMemoryDetails, { props });
    await open(wrapper);
    expect(wrapper.find('[role="status"]').exists()).toBe(true);
    await wrapper.setProps({ accessToken: "another-user", courseId: "course-2" });
    resolve(response);
    await flushPromises();
    expect(wrapper.text()).not.toContain("这是末尾。");
    expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false);
  });
});
