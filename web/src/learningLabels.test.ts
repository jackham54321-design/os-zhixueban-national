import { describe, expect, it } from "vitest";
import curriculum from "../../scripts/beginner_full_path/data/curriculum.json";
import { reviewLabel, stageTopics, topicLabel } from "./learningLabels";

describe("readable curriculum labels", () => {
  it("shows the requested three topics as separate items", () => {
    const stage = curriculum.stages.find(item => item.stage_id === "STG-01-2")!;
    const names = new Map(curriculum.lessons.map(item => [item.anchor_id, item.title]));
    const objective = `学完 ${stage.lesson_anchor_ids.map(id => names.get(id)).join("、")}，能完成概念辨析、迁移与期末题。`;
    expect(stageTopics(objective)).toEqual([
      "并发、共享、虚拟、异步", "系统调用", "用户态、内核态与特权指令"
    ]);
  });

  it("covers all current stages without losing their topic order", () => {
    const names = new Map(curriculum.lessons.map(item => [item.anchor_id, item.title]));
    expect(curriculum.lessons).toHaveLength(64);
    expect(curriculum.stages).toHaveLength(21);
    for (const stage of curriculum.stages) {
      const titles = stage.lesson_anchor_ids.map(id => names.get(id)!);
      expect(stageTopics(titles.join("、"))).toEqual(titles);
      expect(stageTopics(titles.map(topicLabel).join("、"))).toEqual(titles.map(topicLabel));
      expect(stageTopics(`学完 ${titles.join("、")}，能完成概念辨析、迁移与期末题。`))
        .toEqual(titles.map(topicLabel));
    }
  });

  it("preserves the nine distinct topics and their internal punctuation in process control", () => {
    const titles = curriculum.lessons.filter(lesson => lesson.stage_id === "STG-02-2").map(lesson=>lesson.title);
    const lines = stageTopics(titles.join("、"));
    expect(lines).toHaveLength(9);
    expect(lines[0]).toBe("进程控制：创建、终止、阻塞与唤醒");
    expect(lines[1]).toBe("进程通信：共享存储、消息与管道");
    expect(lines[3]).toBe("同步、互斥、临界资源与临界区");
    expect(lines[7]).toBe("生产者—消费者：三个信号量谁先动");
    expect(lines.join("、")).toBe(titles.join("、"));
    const unknown="进程控制：创建、终止、阻塞与唤醒、其他课程：新的要求";
    expect(stageTopics(unknown)).toEqual([unknown]);
  });

  it("keeps meaningful distinctions and unknown or historical course text", () => {
    expect(topicLabel("进程状态：运行、就绪、阻塞")).toBe("进程状态：运行、就绪、阻塞");
    expect(topicLabel("进程控制：创建、终止、阻塞与唤醒")).toContain("创建、终止、阻塞与唤醒");
    const unknown = "学完 文件：条件、版本与权限，完成专项任务。";
    expect(stageTopics(unknown)).toEqual([unknown]);
    expect(topicLabel("未知概念：需要保留的范围")).toBe("未知概念：需要保留的范围");
    expect(reviewLabel("复习 PCB：操作系统给进程的管理档案")).toBe("复习 PCB");
    expect(reviewLabel("复习管程与经典变式：把并发规则收进统一前台")).toBe("复习 管程与经典变式");
    expect(reviewLabel("复习未知概念：需要保留的范围")).toBe("复习未知概念：需要保留的范围");
  });
});
