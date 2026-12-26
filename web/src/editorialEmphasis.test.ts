import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import TeachingBlockRenderer from "./components/TeachingBlockRenderer.vue";
import { editorialEmphasis, editorialText } from "./editorialEmphasis";
import type { TeachingContentBlock } from "./api";
import authoring from "../../scripts/learning_product/data/editorial_lessons.json";

type AuthoredBlock = { type: TeachingContentBlock["block_type"]; text?: string; title?: string; items?: string[] };
const lessons = (authoring as {
  lessons: { point_id: string; brief: AuthoredBlock[]; detail: AuthoredBlock[] }[];
}).lessons;

describe("editorial emphasis", () => {
  it.each(lessons)("renders curated emphasis in both readings of $point_id without changing text", async lesson => {
    const blocks = (["brief", "detail"] as const).flatMap(layer => lesson[layer].map((block, index) => ({
      source_id: `ED-${lesson.point_id}-${layer}-${String(index + 1).padStart(2, "0")}`,
      block_order: index + 1, block_type: block.type, text: block.text ?? null, title: block.title ?? null,
      payload: { reading_layer: layer, ...(block.items ? { items: block.items } : {}) },
      asset_source_id: null, asset_url: null, source_reference: "reviewed lesson"
    })));
    const wrapper = mount(TeachingBlockRenderer, { props: { accessToken: "fixture", pathType: "beginner", blocks } });
    for (const layer of ["brief", "detail"] as const) {
      const texts = lesson[layer].flatMap(block => [block.text ?? "", ...(block.items ?? [])]);
      for (const phrase of editorialEmphasis[lesson.point_id][layer]) {
        expect(texts.some(text => text.includes(phrase)), `missing ${lesson.point_id}/${layer}: ${phrase}`).toBe(true);
      }
      await wrapper.get(`#reading-${layer}-tab`).trigger("click");
      const panel = wrapper.get(`#reading-${layer}`);
      expect(panel.isVisible()).toBe(true);
      expect(panel.findAll("strong.editorial-emphasis").length).toBeGreaterThan(0);
      expect(panel.text()).not.toContain("**");
      for (const block of blocks.filter(block => block.payload.reading_layer === layer && block.text)) {
        const selector = block.block_type === "formula" ? ".teaching-formula" : "p";
        const rendered = wrapper.get(`#teaching-block-${block.source_id} ${selector}`).element.cloneNode(true) as Element;
        for (const math of rendered.querySelectorAll(".course-math")) {
          math.replaceWith(document.createTextNode(math.querySelector("annotation")!.textContent!));
        }
        expect(rendered.textContent?.trim()).toBe(block.text);
      }
    }
    wrapper.unmount();
  });

  it("leaves historical and shared content unchanged", () => {
    const text = "基础系统软件和原语（Primitive）";
    for (const id of ["old-block", "ED-KP-01-029-demo", "ED-KP-02-010-shared-01"]) {
      expect(editorialText(id, text)).toEqual([{ text, tag: "span" }]);
    }
  });

  it("renders author-supplied sample emphasis without changing or interpreting the text", () => {
    const text = "先取砖，再V(M1)。<img src=x>";
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "final_review", blocks: [{
        source_id: "FINAL-PV-brief-01", block_order: 1, block_type: "paragraph",
        text, title: null, payload: { reading_layer: "brief", emphasis: ["V(M1)", null, ""] },
        asset_source_id: null, asset_url: null, source_reference: "original school source"
      }]
    } });
    expect(wrapper.get(".teaching-prose").text()).toBe(text);
    expect(wrapper.get("strong.editorial-emphasis").text()).toBe("V(M1)");
    expect(wrapper.find("img").exists()).toBe(false);
    wrapper.unmount();
  });

  it("renders 408 annotations in both reading layers and preserves unknown IDs", async () => {
    const point = "OS408-SC-KP-02";
    const blocks = (["brief", "detail"] as const).map((layer, index) => ({
      source_id: `OS408-ED-SC-KP-02-${layer}-01`, block_order: index + 1,
      block_type: "paragraph" as const, text: `判断依据：${editorialEmphasis[point][layer][0]}。`,
      title: null, payload: { reading_layer: layer },
      asset_source_id: null, asset_url: null, source_reference: "reviewed 408 sample"
    }));
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "exam_408", blocks, fusionSections: true
    } });
    for (const [index, layer] of (["brief", "detail"] as const).entries()) {
      await wrapper.get(`#reading-${layer}-tab`).trigger("click");
      expect(wrapper.get(`#reading-${layer}`).isVisible()).toBe(true);
      expect(wrapper.get(`#reading-${layer} strong.editorial-emphasis`).text())
        .toBe(editorialEmphasis[point][layer][0]);
      expect(wrapper.get(`#reading-${layer} p`).text()).toBe(blocks[index].text);
    }
    expect(editorialText("OS408-ED-UNKNOWN-KP-99-brief-01", "保留原文"))
      .toEqual([{ text: "保留原文", tag: "span" }]);
    wrapper.unmount();
  });

  it("escapes content and preserves text adjacent to emphasis", () => {
    const phrase = editorialEmphasis["KP-01-029"].brief[0];
    const text = `${phrase}<img src=x onerror=alert(1)>与${phrase}`;
    const wrapper = mount(TeachingBlockRenderer, { props: {
      accessToken: "fixture", pathType: "beginner", blocks: [{
        source_id: "ED-KP-01-029-brief-01", block_order: 1, block_type: "paragraph",
        text, title: null, payload: { reading_layer: "brief" },
        asset_source_id: null, asset_url: null, source_reference: "fixture"
      }]
    } });
    expect(wrapper.find("img,script").exists()).toBe(false);
    expect(wrapper.get(".teaching-prose").text()).toBe(text);
    expect(wrapper.findAll("strong").map(part => part.text())).toEqual([phrase, phrase]);
    wrapper.unmount();
  });
});
