import { beforeEach, describe, expect, it, vi } from "vitest";
import { clearReaderCheckpointSession, readReaderCheckpoint, saveReaderCheckpoint } from "./readerCheckpointSession";

beforeEach(() => { sessionStorage.clear(); vi.restoreAllMocks(); });

describe("course self-check browser session", () => {
  it("restores an unfinished choice only for the same content version and question", () => {
    const response = { selected: "B", reflection: "", submitted: false };
    expect(saveReaderCheckpoint("course:version-one:point", "checkpoint", "original-question", response)).toBe(true);
    expect(readReaderCheckpoint("course:version-one:point", "checkpoint", "original-question")).toEqual(response);
    expect(readReaderCheckpoint("course:version-two:point", "checkpoint", "original-question")).toBeUndefined();
    expect(readReaderCheckpoint("course:version-one:point", "checkpoint", "revised-question")).toBeUndefined();
  });

  it("clears classroom choices at logout without clearing authentication or other applications", () => {
    sessionStorage.setItem("unrelated-preview", "keep");
    sessionStorage.setItem("os-agent-access-token", "test-session");
    sessionStorage.setItem("os408-past-exam:owned-question:content-hash", "owned-self-check");
    sessionStorage.setItem("os-agent:practice-draft:owned-session:owned-attempt", "owned-formal-draft");
    saveReaderCheckpoint("course:version:point", "checkpoint", "question", { selected: "A", reflection: "", submitted: true });
    clearReaderCheckpointSession();
    expect(readReaderCheckpoint("course:version:point", "checkpoint", "question")).toBeUndefined();
    expect(sessionStorage.getItem("unrelated-preview")).toBe("keep");
    expect(sessionStorage.getItem("os-agent-access-token")).toBe("test-session");
    expect(sessionStorage.getItem("os408-past-exam:owned-question:content-hash")).toBeNull();
    expect(sessionStorage.getItem("os-agent:practice-draft:owned-session:owned-attempt")).toBeNull();
  });

  it("keeps storage failures from blocking practice or logout", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("storage unavailable"); });
    expect(saveReaderCheckpoint("course:version:point", "checkpoint", "question", { selected: "A", reflection: "", submitted: false })).toBe(false);
    expect(() => clearReaderCheckpointSession()).not.toThrow();
  });
});
