import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import { mathTextFragment, splitMathText } from "./mathText";
import { loadMathEngine } from "./mathTextDirective";
import { installHtmlMath } from "./mathHtmlRuntime";
import QaAnswerText from "./components/QaAnswerText.vue";
import FormativeCheckpoint from "./components/FormativeCheckpoint.vue";

function render(text: string): HTMLDivElement {
  const el = document.createElement("div");
  el.append(mathTextFragment(text));
  return el;
}

describe("shared mathematical typography", () => {
  it.each(["2^32", "1024^2", "2^12B", "2^{n+1}", "2^(10+10)", "2^(8(8−s))", "10^-3", "2^(2^10)"])("typesets the complete power in %s", (text) => {
    const el = render(text);
    expect(el.querySelector("msup")).not.toBeNull();
    expect(el.querySelector("annotation")?.textContent).toBe(text === "2^12B" ? "2^12" : text);
    if (text === "2^12B") expect(el.lastChild?.textContent).toBe("B");
  });
  it.each(["F_FIFO", "F_LRU", "P_i", "x_{k+1}", "log_2"])("typesets mathematical subscripts in %s", (text) => {
    expect(render(text).querySelector("msub")).not.toBeNull();
  });
  it("renders explicit fractions, roots, sums, Greek letters and relations", () => {
    const el = render(String.raw`结果：$\frac{a+b}{c}$，\(\sqrt{x_i}\)，$$\sum_{i=1}^{n} i\leq n^2$$，\alpha`);
    expect(el.querySelector("mfrac")).not.toBeNull();
    expect(el.querySelector("msqrt")).not.toBeNull();
    expect(el.querySelector(".course-math--display")).not.toBeNull();
    expect(el.querySelectorAll("math")).toHaveLength(4);
  });
  it.each(["/Users/learner/F_FIFO.md", "source_id", "field_name", "https://example.test/a_b/2^32", "3/4步", "$5 and $10", "`2^32`", "2^(未完成", "<img src=x onerror=alert(1)>"])("leaves non-math or malformed text intact: %s", (text) => {
    const el = render(text);
    expect(el.querySelector("math,img,script,a")).toBeNull();
    expect(el.textContent).toBe(text);
  });
  it("retains invalid TeX verbatim and never enables links or injected HTML", () => {
    for (const text of [String.raw`$\unknown{x}$`, String.raw`$\href{javascript:alert(1)}{2^3}$`, String.raw`$\htmlClass{evil}{x}$`]) {
      const el = render(text);
      expect(el.querySelector("a,img,script,.evil")).toBeNull();
    }
    const invalid = String.raw`$\frac{1}{$`;
    expect(render(invalid).textContent).toBe(invalid);
  });
  it("keeps emphasis, literal code and reactive updates under Vue ownership", async () => {
    await loadMathEngine();
    const wrapper = mount(QaAnswerText, { props: { text: "**容量2^32**与 `2^12`\n\n```c\nx = 2^3;\n```" } });
    expect(wrapper.find("strong math").exists()).toBe(true);
    expect(wrapper.get("pre code").text()).toBe("x = 2^3;");
    expect(wrapper.findAll("code math")).toHaveLength(0);
    await wrapper.setProps({ text: "换成 $\\frac{1}{2}$" });
    expect(wrapper.findAll("math")).toHaveLength(1);
    expect(wrapper.find("mfrac").exists()).toBe(true);
    await wrapper.setProps({ text: null });
    expect(wrapper.text()).toBe("");
    expect(wrapper.findAll("math")).toHaveLength(0);
    wrapper.unmount();
  });
  it("formats revealed answers while keeping editable answers literal", async () => {
    await loadMathEngine();
    const wrapper = mount(FormativeCheckpoint, { props: {
      id: "math-check", prompt: "2^32有多大？", options: [], answer: "2^(10+10)", explanation: "F_FIFO 与 F_LRU"
    } });
    expect(wrapper.findAll("msup")).toHaveLength(1);
    await wrapper.get("textarea").setValue("2^32");
    expect((wrapper.get("textarea").element as HTMLTextAreaElement).value).toBe("2^32");
    await wrapper.get("form").trigger("submit");
    expect(wrapper.findAll("msup").length).toBeGreaterThan(1);
    expect(wrapper.findAll("msub")).toHaveLength(2);
    wrapper.unmount();
  });
  it("typesets standalone HTML initially and after the original script updates it", async () => {
    const host = document.createElement("div");
    host.innerHTML = '<p id="formula">2^32</p><input value="2^12"><pre>2^10</pre><code>F_FIFO</code><span data-math-literal>2^8</span><svg><text>2^16</text></svg>';
    document.body.append(host);
    const stop = installHtmlMath();
    expect(host.querySelector("#formula msup")).not.toBeNull();
    const formula = host.querySelector("#formula")!;
    formula.textContent = "2^(8(8−s))";
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(formula.querySelectorAll("math")).toHaveLength(1);
    expect(formula.querySelector("annotation")?.textContent).toBe("2^(8(8−s))");
    formula.textContent = "待计算";
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(formula.textContent).toBe("待计算");
    expect(host.querySelectorAll("pre math,code math,svg math,[data-math-literal] math")).toHaveLength(0);
    expect(host.querySelector("input")?.value).toBe("2^12");
    stop(); host.remove();
  });
  it("recognizes adjacent prose and only the mathematical spans", () => {
    expect(splitMathText("容量2^32B，缺页F_FIFO次").map((p) => p.source).join("")).toBe("容量2^32B，缺页F_FIFO次");
    expect(render("容量2^32B，缺页F_FIFO次").querySelectorAll("math")).toHaveLength(2);
  });
  it.each(["2^32/2^12", "F_FIFO/F_LRU"])("formats both sides of a mathematical ratio: %s", (text) => {
    expect(render(text).querySelectorAll("math")).toHaveLength(2);
  });
});
