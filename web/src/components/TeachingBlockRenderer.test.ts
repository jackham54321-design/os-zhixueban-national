import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ref } from "vue";
import { motionEnabledKey } from "../uiPreferences";

import type { CheckpointAttempt, TeachingContentBlock } from "../api";
import TeachingBlockRendererSource from "./TeachingBlockRenderer.vue?raw";
import TeachingBlockRenderer from "./TeachingBlockRenderer.vue";

const sourceReference = "OS408-PT-L01";

it('labels only the network segment in final references while preserving teacher provenance and other paths',()=>{
  const raw='本校老师课件.pptx 物理幻灯片3；2022_年上海海洋大学计算机科学与技术专业_操作系统_科目期末试卷.md 关联题；Markdown实际行10—13';
  const blocks=[block(1,'paragraph',{text:'本校讲解',source_reference:raw})];
  const final=mount(TeachingBlockRenderer,{props:{accessToken:'token',blocks,pathType:'final_review',fusionSections:true}});
  expect(final.get('[data-ui-key="lesson-sources"]').text()).toContain('本校老师课件.pptx 物理幻灯片3；网络参考卷（非本校真题）｜2022_年上海海洋');
  final.unmount();
  const other=mount(TeachingBlockRenderer,{props:{accessToken:'token',blocks,pathType:'exam_408',fusionSections:true}});
  expect(other.get('[data-ui-key="lesson-sources"]').text()).toContain(raw);
  expect(other.text()).not.toContain('网络参考卷（非本校真题）');other.unmount();
  const missing=mount(TeachingBlockRenderer,{props:{accessToken:'token',blocks:[block(1,'paragraph',{text:'未提供来源元数据',source_reference:''})],pathType:'final_review',fusionSections:true}});
  expect(missing.text()).toContain('未提供来源元数据');
  expect(missing.find('[data-ui-key="lesson-sources"]').exists()).toBe(false);missing.unmount();
});

function block(
  block_order: number,
  block_type: TeachingContentBlock["block_type"],
  overrides: Partial<TeachingContentBlock> = {}
): TeachingContentBlock {
  return {
    source_id: `OS408-PT-BLK-${String(block_order).padStart(3, "0")}`,
    block_order,
    block_type,
    title: null,
    text: null,
    payload: null,
    asset_source_id: null,
    asset_url: null,
    source_reference: sourceReference,
    ...overrides
  };
}

const allBlocks: TeachingContentBlock[] = [
  block(1, "heading", { title: "1.1 操作系统的概念" }),
  block(2, "paragraph", { text: "操作系统是系统软件。" }),
  block(3, "definition", {
    title: "定义",
    text: "控制和管理整个计算机系统的硬件与软件资源。"
  }),
  block(4, "bullet_list", { payload: ["处理机", "存储器", "文件"] }),
  block(5, "numbered_list", { payload: { items: ["先理解", "再做题"] } }),
  block(6, "formula", { text: "周转时间 = 完成时间 - 到达时间" }),
  block(7, "example", { title: "例", text: "批处理系统示例。" }),
  block(8, "exam_tip", { text: "注意区分并发与并行。" }),
  block(9, "warning", { text: "不要把程序等同于进程。" }),
  block(10, "image", {
    title: "操作系统作为用户与硬件的接口",
    payload: {
      alt_text: "用户、操作系统与计算机硬件的层次关系图",
      caption: "图 1.1 操作系统所处的层次"
    },
    asset_source_id: "OS408-PT-ASSET-KP-01-001",
    asset_url:
      "/api/v1/learning/knowledge-points/OS408-PT-KP-01-001/assets/" +
      "OS408-PT-ASSET-KP-01-001?course_id=course-1&stage_source_id=" +
      "OS408-PT-STG-01-01&path_type=exam_408"
  }),
  block(11, "table", {
    title: "系统类型对照",
    payload: {
      headers: ["类型", "特点"],
      rows: [
        ["批处理", "吞吐量高"],
        ["分时", "交互性强"]
      ]
    }
  }),
  block(12, "summary", { text: "操作系统兼具管理者与接口角色。" })
];

describe("TeachingBlockRenderer", () => {
  it("only enhances the exact authorised dispatch figure, retaining the original and step gate", async () => {
    const fixture = [
      block(4, "image", {
        source_id:"BEGIN-FULL-BLK-022-04", payload:{diagram_spec_id:"DIA-BEGIN-FULL-016",alt_text:"原图"},
        asset_source_id:"BEGIN-FULL-ASSET-016",
        asset_url:"/api/v1/learning/knowledge-points/KP-03-007/assets/BEGIN-FULL-ASSET-016?course_id=one&stage_source_id=STG-03-2&path_type=beginner"
      }),
      block(5, "example", {
        source_id:"BEGIN-FULL-BLK-022-05",
        text:"A(到达0,服务3)、B(1,6)、C(2,4)、D(3,2)，单位 ms，均非抢占。分别画三种顺序。",
        payload:{kind:"worked_example",steps:["原有推演内容"],conclusion:"原有结论"}
      })
    ];
    vi.stubGlobal("fetch",vi.fn(async()=>new Response(new Blob(["png"],{type:"image/png"}),{headers:{"Content-Type":"image/png"}})));
    const wrapper = mount(TeachingBlockRenderer, {attachTo:document.body,props:{
      blocks:fixture,pathType:"beginner",accessToken:"fixture",fusionSections:true,dispatchLab:true,interactiveExamples:true
    }});
    await flushPromises();
    expect(wrapper.get(".cpu-figure").isVisible()).toBe(true);
    expect(wrapper.get("img").attributes("alt")).toBe("原图");
    expect(wrapper.find("iframe").exists()).toBe(false);
    expect(wrapper.text()).not.toContain("原有结论");
    await wrapper.get(".dispatch-figure-actions button").trigger("click");
    expect(wrapper.get("img").isVisible()).toBe(true);
    expect(wrapper.get(".cpu-figure").isVisible()).toBe(false);
    await wrapper.get(".example-step-controls button").trigger("click");
    expect(wrapper.text()).toContain("原有结论");
    const details = wrapper.get("details.cpu-dispatch");
    (details.element as HTMLDetailsElement).open=true;
    await details.trigger("toggle");
    expect(wrapper.get("iframe").attributes("sandbox")).toBe("allow-scripts");
    await wrapper.setProps({blocks:[fixture[0],{...fixture[1],text:"不同的题干"}]});
    await flushPromises();
    expect(wrapper.find(".cpu-figure").exists()).toBe(false);
    expect(wrapper.find(".cpu-dispatch").exists()).toBe(false);
    expect(wrapper.get("img").isVisible()).toBe(true);
    await wrapper.setProps({blocks:fixture,dispatchLab:false});
    expect(wrapper.find(".cpu-figure").exists()).toBe(false);
    wrapper.unmount();
  });
  function schoolLesson() {
    return [
      block(1, "paragraph", { source_id: "summary", text: "提要", payload: { reading_layer: "brief" } }),
      block(2, "heading", { source_id: "units", title: "单位换算", payload: { reading_layer: "detail" } }),
      block(3, "heading", { source_id: "lookup", title: "查页表", payload: { reading_layer: "detail" } }),
      block(4, "example", { source_id: "question", payload: {
        reading_layer: "shared", kind: "checkpoint", assessment_mode: "formative_not_graded",
        prompt: "计算物理地址", options: { A: "正确结果", B: "页框查错", C: "单位算错" },
        answer_key: "A", hints: ["先查页表"], option_feedback: { B: "查到另一页的页框", C: "没有换算KB" },
        remediation_by_option: { B: "lookup", C: "units" }, remediation_label: "回看这一步讲解",
        return_question_label: "返回原题", lesson_end_note: "可以先暂停", lesson_complete_note: "可以结束",
        lesson_assisted_end_note: "下次换道新题，不看提示独立完成"
      } })
    ];
  }
  function savedLesson(blocks = schoolLesson()) {
    const submissions: CheckpointAttempt[] = [];
    vi.stubGlobal("fetch", vi.fn<typeof fetch>(async (url, init) => {
      if (String(url).includes("checkpoint-progress")) return new Response(JSON.stringify({ attempts: [], review_available_at: null }), { status: 200 });
      const attempt = JSON.parse(String(init?.body)) as CheckpointAttempt;
      submissions.push(attempt);
      return new Response(JSON.stringify({
        event_id: attempt.client_event_id, block_source_id: attempt.block_source_id,
        selected: attempt.selected, reflection: attempt.reflection, correct: attempt.selected === "A",
        independent: attempt.selected === "A" && !attempt.hints_used && !attempt.explanation_viewed,
        hints_used: attempt.hints_used, explanation_viewed: attempt.explanation_viewed,
        delayed_review_passed: false, practice_role: "concept", submitted_at: "2026-12-02T00:00:00Z"
      }), { status: 200 });
    }));
    const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body, props: {
      accessToken: "fixture", blocks, pathType: "beginner", fusionSections: true,
      checkpointScope: `test-school-${crypto.randomUUID()}`,
      checkpointContext: { course_id: "course", content_version_id: "version", course_path_binding_id: "binding",
        stage_source_id: "stage", knowledge_point_source_id: "paging", path_type: "beginner" }
    } });
    return { wrapper, submissions };
  }
  it.each([["B", "lookup"], ["C", "units"]])("links saved wrong option %s to its own explanation and returns without losing the answer", async (choice, target) => {
    const scroll = vi.fn();
    const descriptor = Object.getOwnPropertyDescriptor(Element.prototype, "scrollIntoView");
    Object.defineProperty(Element.prototype, "scrollIntoView", { value: scroll, configurable: true });
    const { wrapper, submissions } = savedLesson();
    try {
      await flushPromises();
      expect(wrapper.get("#reading-detail-tab").attributes("aria-selected")).toBe("true");
      await wrapper.get("#reading-brief-tab").trigger("click");
      // Clicking an already-selected sticky tab must still return to its text.
      await wrapper.get("#reading-brief-tab").trigger("click");
      await wrapper.get(`input[value="${choice}"]`).setValue();
      await wrapper.get("form").trigger("submit");
      await flushPromises();
      const link = wrapper.get("#teaching-block-question > a.learning-link");
      expect(link.attributes("href")).toBe(`#teaching-block-${target}`);
      expect(submissions).toHaveLength(1);
      await link.trigger("click");
      expect(wrapper.get("#reading-detail-tab").attributes("aria-selected")).toBe("true");
      expect(wrapper.get(`#teaching-block-${target} .remediation-return`).text()).toContain("返回原题");
      await wrapper.get(".remediation-return").trigger("click");
      expect((wrapper.get(`input[value="${choice}"]`).element as HTMLInputElement).checked).toBe(true);
      expect(wrapper.get("fieldset").attributes("disabled")).toBeDefined();
      expect(wrapper.find(".remediation-return").exists()).toBe(false);
      expect(scroll.mock.contexts.map(item => (item as Element).id)).toEqual([
        "reading-brief", "reading-brief", `teaching-block-${target}`, "teaching-block-question"
      ]);
      expect(submissions).toHaveLength(1);
    } finally {
      wrapper.unmount();
      if (descriptor) Object.defineProperty(Element.prototype, "scrollIntoView", descriptor);
      else Reflect.deleteProperty(Element.prototype, "scrollIntoView");
    }
  });
  it("does not create remediation links for blocks outside the current lesson", async () => {
    const blocks = schoolLesson();
    blocks[3]!.payload = { ...blocks[3]!.payload, remediation_by_option: { B: "another-lesson" } };
    const { wrapper } = savedLesson(blocks);
    await flushPromises();
    await wrapper.get('input[value="B"]').setValue();
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(wrapper.find("#teaching-block-question > a.learning-link").exists()).toBe(false);
    wrapper.unmount();
  });
  it.each([false, true])("uses saved assistance evidence in the end note (hint=%s), without grading an empty submission", async (hint) => {
    const { wrapper, submissions } = savedLesson();
    await flushPromises();
    await wrapper.get("form").trigger("submit");
    expect(submissions).toHaveLength(0);
    expect(wrapper.get(".lesson-end-note").text()).toBe("可以先暂停");
    if (hint) await wrapper.get(".checkpoint-hints button").trigger("click");
    await wrapper.get('input[value="A"]').setValue();
    await wrapper.get("form").trigger("submit");
    await flushPromises();
    expect(wrapper.get(".lesson-end-note").text()).toBe(hint ? "下次换道新题，不看提示独立完成" : "可以结束");
    expect(submissions).toHaveLength(1);
    wrapper.unmount();
  });
  it("keeps a selected checkpoint answer when switching reading layers", async () => {
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "beginner", fusionSections: true,
      blocks: [
        block(1, "paragraph", { text: "提要", payload: { reading_layer: "brief" } }),
        block(2, "paragraph", { text: "详解", payload: { reading_layer: "detail" } }),
        block(3, "example", { payload: { reading_layer: "shared", kind: "checkpoint", assessment_mode: "formative_not_graded", prompt: "谁管理资源？", options: { A: "操作系统", B: "文档" }, answer_key: "A" } })
      ]
    } });
    const answer = wrapper.findAll("input[type=radio]")[1]!;
    await answer.setValue();
    await wrapper.get("#reading-detail-tab").trigger("click");
    await wrapper.get("#reading-brief-tab").trigger("click");
    expect((answer.element as HTMLInputElement).checked).toBe(true);
    expect(wrapper.findAll("[data-testid='teaching-checkpoint']")).toHaveLength(1);
    wrapper.unmount();
  });
  it("switches reading layers without remounting the shared demo or resetting its position", async () => {
    const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body, props: {
      accessToken: "fixture", pathType: "beginner", fusionSections: true,
      blocks: [
        block(1, "paragraph", { text: "核心结论", payload: { reading_layer: "brief" } }),
        block(2, "paragraph", { text: "具体场景", payload: { reading_layer: "detail" } }),
        block(3, "example", { payload: { reading_layer: "shared", kind: "service_demo" } }),
        block(4, "example", { payload: { reading_layer: "shared", kind: "checkin_demo" } }),
        block(5, "example", { payload: { reading_layer: "shared", kind: "pv_order_demo" } }),
        block(6, "example", { payload: { reading_layer: "shared", kind: "dispatch_compare_demo" } }),
        block(7, "example", { payload: { reading_layer: "shared", kind: "banker_safety_demo" } }),
        block(8, "example", { payload: { reading_layer: "shared", kind: "relocation_demo" } })
      ]
    } });
    expect(wrapper.get("#reading-brief").isVisible()).toBe(false);
    expect(wrapper.get("#reading-detail").isVisible()).toBe(true);
    const demo = wrapper.get(".save-video-demo").element;
    const htmlDemo = wrapper.get('iframe[title="两个检票入口的计数推演"]');
    expect(htmlDemo.attributes("sandbox")).toBe("allow-scripts");
    const htmlFrame = htmlDemo.element;
    const pvFrame = wrapper.get('iframe[title="一个信号量的两种执行顺序"]');
    expect(pvFrame.attributes("sandbox")).toBe("allow-scripts");
    expect(pvFrame.attributes("referrerpolicy")).toBe("no-referrer");
    const pvElement = pvFrame.element;
    const batchFrames = ["三种调度规则的逐次对比", "银行家算法的安全性试算", "地址重定位与边界保护"].map(title => {
      const frame = wrapper.get(`iframe[title="${title}"]`);
      expect(frame.attributes("sandbox")).toBe("allow-scripts");
      expect(frame.attributes("referrerpolicy")).toBe("no-referrer");
      return { title, element: frame.element };
    });
    await wrapper.findAll(".save-controls button")[2]!.trigger("click");
    expect(wrapper.get(".save-explanation").text()).toContain("操作系统接到写入请求");
    await wrapper.get("#reading-detail-tab").trigger("click");
    expect(wrapper.get("#reading-detail").isVisible()).toBe(true);
    expect(wrapper.get(".save-video-demo").element).toBe(demo);
    expect(wrapper.get('iframe[title="两个检票入口的计数推演"]').element).toBe(htmlFrame);
    expect(wrapper.get('iframe[title="一个信号量的两种执行顺序"]').element).toBe(pvElement);
    for (const frame of batchFrames) expect(wrapper.get(`iframe[title="${frame.title}"]`).element).toBe(frame.element);
    expect(wrapper.get(".save-explanation").text()).toContain("操作系统接到写入请求");
    await wrapper.setProps({ readingHash: "#teaching-block-OS408-PT-BLK-001" });
    expect(wrapper.get("#reading-brief-tab").attributes("aria-selected")).toBe("true");
    await wrapper.get("#reading-detail-tab").trigger("click");
    await wrapper.get("#reading-detail-tab").trigger("keydown", { key: "ArrowLeft" });
    expect(wrapper.get("#reading-brief-tab").attributes("aria-selected")).toBe("true");
    expect(document.activeElement?.id).toBe("reading-brief-tab");
    await wrapper.setProps({ blocks: [block(1, "paragraph", { text: "历史版本" })] });
    expect(wrapper.find("[role=tablist]").exists()).toBe(false);
    expect(wrapper.text()).toContain("历史版本");
    wrapper.unmount();
  });

  it("retains an allowlisted supplemental iframe between reading modes", async () => {
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "beginner", fusionSections: true,
      blocks: [
        block(1, "paragraph", { text: "Summary", payload: { reading_layer: "brief" } }),
        block(2, "paragraph", { text: "Detail", payload: { reading_layer: "detail" } }),
        block(3, "example", { payload: { reading_layer: "shared", kind: "supplemental_html_demo", lesson_point_id: "KP-01-005" } })
      ]
    } });
    const frame = wrapper.get(".supplemental-html-demo");
    expect(frame.attributes("src")).toContain("kp-01-005-interactive-r2.html");
    expect(frame.attributes("sandbox")).toBe("allow-scripts");
    expect(frame.attributes("referrerpolicy")).toBe("no-referrer");
    expect(frame.attributes("style")).toContain("--demo-mobile-height");
    const element = frame.element;
    await wrapper.get("#reading-detail-tab").trigger("click");
    await wrapper.get("#reading-brief-tab").trigger("click");
    expect(wrapper.get(".supplemental-html-demo").element).toBe(element);
    wrapper.unmount();
  });

  it("sends the global motion preference to both opted-in lessons without reloading them", async () => {
    const motion = ref(true);
    const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body,
      global: { provide: { [motionEnabledKey as symbol]: motion } },
      props: { accessToken: "fixture", pathType: "beginner", blocks: [
        block(1, "example", { payload: { kind: "supplemental_html_demo", lesson_point_id: "KP-03-011" } }),
        block(2, "example", { payload: { kind: "supplemental_html_demo", lesson_point_id: "KP-01-005" } })
      ] }
    });
    const frames = wrapper.findAll("iframe");
    const frame = frames[0]!;
    const element = frame.element as HTMLIFrameElement;
    const src = frame.attributes("src");
    const receive = vi.spyOn(element.contentWindow!, "postMessage");
    const secondReceive = vi.spyOn((frames[1]!.element as HTMLIFrameElement).contentWindow!, "postMessage");
    await frame.trigger("load");
    await frames[1]!.trigger("load");
    expect(receive).toHaveBeenLastCalledWith({ type: "os-course-motion", enabled: true }, "*");
    motion.value = false;
    await flushPromises();
    expect(receive).toHaveBeenLastCalledWith({ type: "os-course-motion", enabled: false }, "*");
    expect(secondReceive).toHaveBeenLastCalledWith({ type: "os-course-motion", enabled: false }, "*");
    expect(wrapper.findAll("iframe")[0]!.element).toBe(element);
    expect(frame.attributes("src")).toBe(src);
    wrapper.unmount();
  });

  it("does not turn an unknown lesson or payload URL into a frame source", () => {
    for (const point of ["https://example.invalid/foreign.html", "__proto__", "KP-99-999"]) {
      const wrapper = mount(TeachingBlockRenderer, { props: {
        accessToken: "fixture", pathType: "beginner",
        blocks: [block(1, "example", { payload: { kind: "supplemental_html_demo", lesson_point_id: point, url: "https://example.invalid/foreign.html" } })]
      } });
      expect(wrapper.find("iframe").exists()).toBe(false);
      wrapper.unmount();
    }
  });

  it("accepts bounded height updates only from the opted-in child window", async () => {
    const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body, props: {
      accessToken: "fixture", pathType: "beginner", blocks: [
        block(1, "example", { payload: { kind: "supplemental_html_demo", lesson_point_id: "KP-03-011" } }),
        block(2, "example", { payload: { kind: "supplemental_html_demo", lesson_point_id: "KP-01-005" } })
      ]
    } });
    const frames = wrapper.findAll("iframe");
    const frame = frames[0]!.element as HTMLIFrameElement;
    const element = frame;
    const src = frame.src;
    for (const height of ["1200", 0, 3001, Infinity]) {
      window.dispatchEvent(new MessageEvent("message", { source: frame.contentWindow, data: { type: "os-course-height", height } }));
      expect(frame.style.height).toBe("");
    }
    window.dispatchEvent(new MessageEvent("message", { source: window, data: { type: "os-course-height", height: 900 } }));
    expect((frames[1]!.element as HTMLIFrameElement).style.height).toBe("");
    expect(frame.style.height).toBe("");
    window.dispatchEvent(new MessageEvent("message", { source: frame.contentWindow, data: { type: "os-course-height", height: 1234.2 } }));
    expect(frame.style.height).toBe("1235px");
    expect(frame.src).toBe(src);
    expect(wrapper.findAll("iframe")[0]!.element).toBe(element);
    wrapper.unmount();
  });

  it.each(["checkin_demo", "pv_order_demo", "dispatch_compare_demo", "banker_safety_demo", "relocation_demo"])(
    "syncs motion and height for %s without changing its frame", async kind => {
      const motion = ref(true);
      const wrapper = mount(TeachingBlockRenderer, { attachTo: document.body,
        global: { provide: { [motionEnabledKey as symbol]: motion } },
        props: { accessToken: "fixture", pathType: "beginner", blocks: [block(1, "example", { payload: { kind } })] }
      });
      const frame = wrapper.get("iframe");
      const element = frame.element as HTMLIFrameElement;
      const src = frame.attributes("src");
      const receive = vi.spyOn(element.contentWindow!, "postMessage");
      await frame.trigger("load");
      expect(receive).toHaveBeenLastCalledWith({ type: "os-course-motion", enabled: true }, "*");
      motion.value = false;
      await flushPromises();
      expect(receive).toHaveBeenLastCalledWith({ type: "os-course-motion", enabled: false }, "*");
      window.dispatchEvent(new MessageEvent("message", { source: element.contentWindow, data: { type: "os-course-height", height: 980.2 } }));
      expect(element.style.height).toBe("981px");
      expect(frame.element).toBe(element);
      expect(frame.attributes("src")).toBe(src);
      expect(frame.attributes("sandbox")).toBe("allow-scripts");
      wrapper.unmount();
    }
  );

  it("keeps every API block exactly once across the three reading sections", () => {
    const checkpoint = block(13, "example", { payload: { kind: "checkpoint", assessment_mode: "formative_not_graded", prompt: "先写判断", answer: "依据条件" } });
    const wrapper = mount(TeachingBlockRenderer, { props: { accessToken: "fixture", pathType: "beginner", blocks: [...allBlocks.filter(item => item.block_type !== "image"), checkpoint], fusionSections: true } });
    const ids = wrapper.findAll("[data-teaching-block]").map(item => item.attributes("id"));
    expect(ids).toHaveLength(12);
    expect(new Set(ids).size).toBe(12);
    expect(wrapper.get("#fusion-worked-title").text()).toContain("亲手走通一次");
    expect(wrapper.get("#fusion-selfcheck-title").text()).toContain("检验自己的理解");
    expect(wrapper.findAll("[data-testid='teaching-checkpoint']")).toHaveLength(1);
  });
  it("reveals worked steps and the conclusion in order only when opted in", async () => {
    const example = block(1, "example", { text: "先独立计算。", payload: {
      steps: ["先看已到达的任务。", "再比较剩余时间。"], conclusion: "选择最短剩余时间。"
    } });
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "exam_408", blocks: [example], interactiveExamples: true
    } });
    expect(wrapper.text()).not.toContain("先看已到达的任务");
    expect(wrapper.text()).not.toContain("选择最短剩余时间");
    await wrapper.get(".example-step-controls button").trigger("click");
    expect(wrapper.text()).toContain("先看已到达的任务");
    expect(wrapper.text()).not.toContain("再比较剩余时间");
    await wrapper.findAll(".example-step-controls button")[1]!.trigger("click");
    expect(wrapper.text()).toContain("选择最短剩余时间");
    await wrapper.findAll(".example-step-controls button")[2]!.trigger("click");
    expect(wrapper.text()).not.toContain("选择最短剩余时间");
    await wrapper.setProps({ interactiveExamples: false });
    expect(wrapper.text()).toContain("先看已到达的任务");
    expect(wrapper.text()).toContain("选择最短剩余时间");
  });
  it.each(["beginner", "final_review", "exam_408"] as const)(
    "uses the correct exam context and avoids doubled labels for %s", (pathType) => {
      const wrapper = mount(TeachingBlockRenderer, {
        props: { accessToken: "fixture", pathType, blocks: [
          block(1, "exam_tip", { text: "写清资源管理职责。" }),
          block(2, "example", { payload: {
            clue: "题眼：有限资源", conclusion: "结论：统一管理"
          } })
        ] }
      });
      expect(wrapper.text()).toContain(pathType === "exam_408" ? "考研提示" : "期末拿分提示");
      expect(wrapper.text()).toContain("结论：统一管理");
      expect(wrapper.text()).not.toContain("结论：结论：");
      expect(wrapper.text()).not.toContain("题眼：题眼：");
    }
  );

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders every contracted block with constrained Vue templates", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      new Response(new Blob(["png"], { type: "image/png" }), {
        status: 200,
        headers: { "Content-Type": "image/png" }
      })
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(TeachingBlockRenderer, {
      props: {
        accessToken: "private-token",
        blocks: allBlocks,
        pathType: "exam_408"
      }
    });
    await flushPromises();

    expect(wrapper.findAll("[data-teaching-block]")).toHaveLength(12);
    expect(wrapper.get("[data-original-teaching-content]").attributes("aria-label"))
      .toBe("原创 408 教学内容");
    expect(wrapper.text()).toContain("原创讲解");
    expect(wrapper.text()).not.toContain("王道");
    expect(wrapper.get("[data-block-type='heading']").text()).toContain(
      "1.1 操作系统的概念"
    );
    expect(wrapper.get("[data-block-type='paragraph']").text()).toContain(
      "操作系统是系统软件"
    );
    expect(wrapper.get("[data-block-type='definition']").text()).toContain(
      "控制和管理"
    );
    expect(wrapper.get("[data-block-type='bullet_list'] ul").text()).toContain(
      "存储器"
    );
    expect(wrapper.get("[data-block-type='numbered_list'] ol").text()).toContain(
      "再做题"
    );
    expect(wrapper.get("[data-block-type='formula'] .teaching-formula").text()).toContain(
      "周转时间"
    );
    expect(wrapper.get("[data-block-type='example']").text()).toContain(
      "批处理系统示例"
    );
    expect(wrapper.get("[data-block-type='exam_tip']").text()).toContain(
      "并发与并行"
    );
    expect(wrapper.get("[data-block-type='warning']").text()).toContain(
      "程序等同于进程"
    );
    expect(wrapper.get("[data-block-type='summary']").text()).toContain(
      "管理者与接口"
    );
    expect(wrapper.get("table caption").text()).toBe("系统类型对照");
    expect(wrapper.findAll("thead th").map((cell) => cell.text())).toEqual([
      "类型",
      "特点"
    ]);
    expect(wrapper.findAll("tbody tr")).toHaveLength(2);

    const image = wrapper.get("figure img");
    expect(image.attributes("alt")).toBe(
      "用户、操作系统与计算机硬件的层次关系图"
    );
    expect(image.attributes("loading")).toBe("lazy");
    expect(image.attributes("decoding")).toBe("async");
    expect(wrapper.get("figure figcaption").text()).toContain(
      "图 1.1 操作系统所处的层次"
    );
    const originalLink = wrapper.get("figure a");
    expect(originalLink.attributes("href")).toMatch(/^blob:/);
    expect(originalLink.attributes("target")).toBe("_blank");
    expect(originalLink.attributes("rel")).toContain("noopener");
    expect(originalLink.text()).toContain("点开看高清原图");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [, init] = fetchMock.mock.calls[0] ?? [];
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer private-token"
    );
    expect(String(fetchMock.mock.calls[0]?.[0])).not.toContain("http");
    expect(TeachingBlockRendererSource).not.toContain("v-html");
  });

  it("shows a verified unavailable state instead of a broken image", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(TeachingBlockRenderer, {
      props: {
        accessToken: "private-token",
        pathType: "exam_408",
        blocks: [
          block(1, "image", {
            title: "尚未通过核验的插图",
            asset_source_id: "OS408-PT-ASSET-PENDING"
          })
        ]
      }
    });
    await flushPromises();

    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.get("[data-image-state='unavailable']").text()).toContain(
      "插图待核验"
    );
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("never sends the bearer token to an external asset URL", async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(TeachingBlockRenderer, {
      props: {
        accessToken: "private-token",
        pathType: "exam_408",
        blocks: [
          block(1, "image", {
            title: "不可信外部图",
            asset_source_id: "OS408-PT-ASSET-EXTERNAL",
            asset_url: "https://attacker.invalid/steal-token.png"
          })
        ]
      }
    });
    await flushPromises();

    expect(fetchMock).not.toHaveBeenCalled();
    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.get("[data-image-state='unavailable']").text()).toContain(
      "插图待核验"
    );
  });

  it("labels beginner content accurately and reveals checkpoint answers only after a choice", async () => {
    const checkpoint = block(1, "example", {
      title: "一分钟自检",
      text: null,
      payload: {
        kind: "checkpoint",
        assessment_mode: "formative_not_graded",
        prompt: "小明双击同一个程序两次，通常得到几个进程？",
        options: {
          A: "始终只有一个",
          B: "通常是两个"
        },
        answer: "B",
        explanation: "程序是静态文件；每次运行通常形成一次独立的动态执行。"
      },
      source_reference: "原创初学者试点 · 第1课"
    });
    const wrapper = mount(TeachingBlockRenderer, {
      props: {
        accessToken: "private-token",
        blocks: [checkpoint],
        pathType: "beginner"
      }
    });
    await flushPromises();

    expect(
      wrapper.get("[data-original-teaching-content]").attributes("aria-label")
    ).toBe("初学者教学内容");
    expect(wrapper.text()).toContain("小明双击同一个程序两次");
    expect(wrapper.text()).toContain("A. 始终只有一个");
    expect(wrapper.text()).toContain("B. 通常是两个");
    const checkpointForm = wrapper.get("form[data-testid='teaching-checkpoint']");
    expect(checkpointForm.text()).not.toContain("参考答案");
    expect(checkpointForm.get("button").attributes("disabled")).toBeDefined();
    await checkpointForm.get('input[value="B"]').setValue();
    await checkpointForm.trigger("submit");
    expect(checkpointForm.text()).toContain("参考答案：B");
    expect(checkpointForm.text()).toContain("每次运行通常形成一次独立的动态执行");
  });

  it("uses a beginner image fallback instead of a 408 label", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () =>
      new Response(new Blob(["png"], { type: "image/png" }), {
        status: 200,
        headers: { "Content-Type": "image/png" }
      })
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(TeachingBlockRenderer, {
      props: {
        accessToken: "private-token",
        pathType: "beginner",
        blocks: [
          block(1, "image", {
            payload: { caption: "流程图" },
            asset_source_id: "BEGIN-FULL-ASSET-001",
            asset_url:
              "/api/v1/learning/knowledge-points/KP-01-029/assets/" +
              "BEGIN-FULL-ASSET-001?course_id=course-1&" +
              "stage_source_id=STG-01-1&path_type=beginner"
          })
        ]
      }
    });
    await flushPromises();

    expect(wrapper.get("img").attributes("alt")).toBe("初学者教学插图");
    expect(wrapper.text()).not.toContain("原创 408 教学插图");
  });
});
