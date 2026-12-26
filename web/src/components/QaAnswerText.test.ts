import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";
import QaAnswerText from "./QaAnswerText.vue";

describe("QaAnswerText", () => {
  it("renders paragraphs, lists, emphasis and code without raw emphasis markers", () => {
    const wrapper = mount(QaAnswerText, { props: { text:
      "先看区别。\n\n1. **方便性**：关注用户。\n   操作更容易。\n2. **有效性**：关注资源。\n\n- 使用 `CPU`\n\n```c\nx < 2;\n```"
    } });
    expect(wrapper.findAll("ol li")).toHaveLength(2);
    expect(wrapper.findAll("ul li")).toHaveLength(1);
    expect(wrapper.get("strong").text()).toBe("方便性");
    expect(wrapper.get("pre code").text()).toBe("x < 2;");
    expect(wrapper.text()).not.toContain("**");
  });
  it("never turns HTML, links or scripts into executable content", () => {
    const text = '**<img src=x onerror=alert(1)>**\n\n<script>alert(2)</script>\n[jump](javascript:alert(3))';
    const wrapper = mount(QaAnswerText, { props: { text } });
    expect(wrapper.find("img,script,a,iframe").exists()).toBe(false);
    expect(wrapper.text()).toContain("<script>alert(2)</script>");
  });
  it("retains unmatched markers as text and accepts empty answers", () => {
    expect(mount(QaAnswerText, { props: { text: "**unfinished" } }).text()).toBe("**unfinished");
    expect(mount(QaAnswerText, { props: { text: null } }).text()).toBe("");
  });
  it("preserves numbered steps separated by blank paragraphs", () => {
    const wrapper = mount(QaAnswerText, { props: { text: "1. 第一项\n\n2. 第二项" } });
    expect(wrapper.findAll("ol").map((list) => list.attributes("start"))).toEqual(["1", "2"]);
  });
  it("renders an existing unruled FIFO step grid without changing cells or its conclusion", () => {
    const text = "序号 | 访问页 | 命中/缺页 | 页框 | 队首→队尾 | 累计缺页\n"
      + "0 | - | 初始 | [空,空,空] | [] | 0\n1 | 1 | 缺页 | [1,空,空] | [1] | 1\n"
      + "2 | 2 | 缺页 | [1,2,空] | [1,2] | 2\n因此命中不改队列。";
    const wrapper = mount(QaAnswerText, { props: { text, tables: true } });
    expect(wrapper.findAll("thead th")).toHaveLength(6);
    expect(wrapper.findAll("tbody tr")).toHaveLength(3);
    expect(wrapper.findAll("tbody tr")[2].findAll("td").map(cell => cell.text()))
      .toEqual(["2", "2", "缺页", "[1,2,空]", "[1,2]", "2"]);
    expect(wrapper.get("p").text()).toBe("因此命中不改队列。");
    expect(wrapper.get('[role="region"]').attributes("tabindex")).toBe("0");
    expect(wrapper.findAll("th").every(cell => cell.attributes("scope") === "col")).toBe(true);
  });
  it("supports ruled tables and preserves code pipes, escaped pipes and inline emphasis", () => {
    const wrapper = mount(QaAnswerText, { props: { tables: true,
      text: "| 名称 | 值 |\n| :--- | ---: |\n| **代码** | `a|b` |\n| 转义 | a\\|b |"
    } });
    expect(wrapper.findAll("tbody tr")).toHaveLength(2);
    expect(wrapper.get("td strong").text()).toBe("代码");
    expect(wrapper.get("td code").text()).toBe("a|b");
    expect(wrapper.findAll("td")[3].text()).toBe("a|b");
  });
  it("keeps model-authored markup escaped inside every table cell", () => {
    const wrapper = mount(QaAnswerText, { props: { tables: true,
      text: "<img src=x onerror=alert(1)> | **标题**\n--- | ---\n<script>alert(2)</script> | [跳转](javascript:alert(3))"
    } });
    expect(wrapper.find("table").exists()).toBe(true);
    expect(wrapper.find("img,script,a,iframe,svg").exists()).toBe(false);
    expect(wrapper.get("th").text()).toContain("<img");
    expect(wrapper.get("td").text()).toContain("<script>");
  });
  it("requires an explicit table opt-in and leaves fenced grids as code", () => {
    const text = "序号 | 页 | 缺页\n0 | - | 0\n1 | 1 | 1";
    expect(mount(QaAnswerText, { props: { text } }).find("table").exists()).toBe(false);
    const code = mount(QaAnswerText, { props: { text: "```text\n" + text + "\n```", tables: true } });
    expect(code.find("table").exists()).toBe(false);
    expect(code.get("pre code").text()).toBe(text);
  });
  it.each([
    "序号 | 页 | 缺页\n0 | - | 0\n1 | 1",
    "序号 | 页 | 缺页\n0 | - | 0\n2 | 1 | 1",
    "状态 A | 状态 B\n可以 | 不一定",
    "命令 | 意义 | 输出\ncat | sort | head",
    "A | B\n--- | ---\n1 | 2 | 3"
  ])("leaves ambiguous or malformed grids readable as text: %s", text => {
    const wrapper = mount(QaAnswerText, { props: { text, tables: true } });
    expect(wrapper.find("table").exists()).toBe(false);
    expect(wrapper.text()).toBe(text);
  });
});
