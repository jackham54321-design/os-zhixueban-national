import { flushPromises, mount } from "@vue/test-utils";
import { defineComponent, ref } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { readUiPreference, revealUiTarget, useDisclosurePreferences, writeUiPreference } from "./uiPreferences";

const Host = defineComponent({
  setup() {
    const root = ref<HTMLElement | null>(null), owner = ref("student-a"), page = ref("course-page"), version = ref("v1"), transient = ref(false);
    useDisclosurePreferences(root, owner, page);
    return { root, owner, page, version, transient };
  },
  template: `<main ref="root" :data-ui-version="version"><details data-fold-section="auxiliary" :data-ui-transient="transient ? '' : undefined"><summary>辅助说明</summary><p id="target">必要时查看</p></details><details data-test="answer"><summary>查看解析</summary><p>答案</p></details></main>`
});
async function toggle(wrapper: ReturnType<typeof mount>, selector = "details[data-fold-section] summary") {
  (wrapper.get(selector).element as HTMLElement).click();
  await new Promise(done => setTimeout(done, 0)); await flushPromises();
}
beforeEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

describe("UI preferences stay separate from learning evidence", () => {
  it("remembers an explicit auxiliary toggle across remounts", async () => {
    const first = mount(Host); await toggle(first); expect((first.get("details").element as HTMLDetailsElement).open).toBe(true); first.unmount();
    const restored = mount(Host); await flushPromises(); expect((restored.get("details").element as HTMLDetailsElement).open).toBe(true); restored.unmount();
  });
  it("does not carry the same disclosure into another user, page or version", async () => {
    const wrapper = mount(Host); await toggle(wrapper);
    wrapper.vm.owner = "student-b"; await flushPromises(); expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false);
    wrapper.vm.owner = "student-a"; await flushPromises(); expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(true);
    wrapper.vm.version = "v2"; await flushPromises(); expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false);
    wrapper.vm.version = "v1"; wrapper.vm.page = "other-page"; await flushPromises(); expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false); wrapper.unmount();
  });
  it("does not persist answer reveals or a programmatic anchor expansion", async () => {
    const wrapper = mount(Host); await toggle(wrapper, '[data-test="answer"] summary');
    revealUiTarget(wrapper.get("#target").element as HTMLElement); await flushPromises();
    expect(localStorage.length).toBe(0); wrapper.unmount();
    const restored = mount(Host); expect((restored.get("details").element as HTMLDetailsElement).open).toBe(false); restored.unmount();
  });
  it("restores the user's saved choice after a temporary search expansion", async () => {
    const wrapper = mount(Host); await toggle(wrapper); await toggle(wrapper);
    wrapper.vm.transient = true; await flushPromises();
    (wrapper.get("details").element as HTMLDetailsElement).open = true; await flushPromises();
    wrapper.vm.transient = false; await flushPromises();
    expect((wrapper.get("details").element as HTMLDetailsElement).open).toBe(false); wrapper.unmount();
  });
  it("keeps UI preference failures independent from drafts and learning storage", () => {
    sessionStorage.setItem("os-agent:practice-draft:retained", "untouched");
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("storage blocked"); });
    expect(() => writeUiPreference("student-a", "motion", false)).not.toThrow();
    expect(sessionStorage.getItem("os-agent:practice-draft:retained")).toBe("untouched");
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("storage blocked"); });
    expect(readUiPreference("student-a", "motion")).toBeNull();
  });
});
