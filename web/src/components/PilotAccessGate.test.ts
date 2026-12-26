import { mount } from "@vue/test-utils";
import { describe, expect, it } from "vitest";

import type { PilotPolicy, PilotStatus } from "../api";
import PilotAccessGate from "./PilotAccessGate.vue";

const policy: PilotPolicy = {
  consent_version: "privacy-notice-v2",
  policy_sha256: "abc123",
  document: "系统只收集完成学习闭环所需的账户和学习记录。"
};

const awaitingConsent: PilotStatus = {
  roles: ["student"],
  current_consent_granted: false,
  latest_consent_decision: null,
  deletion_request_status: null
};

function mountGate(
  props: Partial<InstanceType<typeof PilotAccessGate>["$props"]> = {}
) {
  return mount(PilotAccessGate, {
    props: {
      policy: null,
      status: null,
      loading: false,
      errorMessage: null,
      successMessage: null,
      runtimeChecks: [],
      systemLoading: false,
      systemError: null,
      ...props
    },
    slots: {
      default: '<div data-test="workspace">学习工作区</div>'
    }
  });
}

describe("PilotAccessGate", () => {
  it("offers mixed-role student consent while keeping the teacher workspace available", async () => {
    const wrapper = mountGate({ policy, status: { ...awaitingConsent, roles: ["student", "teacher"] } });
    expect(wrapper.get("h1").text()).toBe("确认隐私说明");
    expect(wrapper.find("[data-test='workspace']").exists()).toBe(true);
    await wrapper.get("input[type='checkbox']").setValue(true);
    await wrapper.get("form").trigger("submit");
    expect(wrapper.emitted("consent")).toHaveLength(1);
    await wrapper.setProps({ status: { ...awaitingConsent, roles: ["student", "teacher"], current_consent_granted: true } });
    expect(wrapper.find("form").exists()).toBe(false);
    expect(wrapper.find("[data-test='workspace']").exists()).toBe(true);
    wrapper.unmount();
  });
  it("shows only a pending hint while onboarding is in flight and never a trial-code form", () => {
    const wrapper = mountGate({ loading: true });

    expect(wrapper.text()).toContain("正在验证身份");
    expect(wrapper.find("#pilot-token").exists()).toBe(false);
    expect(wrapper.find("[data-test='workspace']").exists()).toBe(false);
    expect(wrapper.find("form").exists()).toBe(false);
  });

  it("requires privacy confirmation without an adult or trial eligibility gate", async () => {
    const wrapper = mountGate({ policy, status: awaitingConsent });

    expect(wrapper.get("h1").text()).toBe("确认隐私说明");
    expect(wrapper.get("[data-test='consent-document']").text()).toContain(
      "学习记录"
    );

    const consentButton = wrapper.get("button[type='submit']");
    expect(consentButton.attributes()).toHaveProperty("disabled");

    const boxes = wrapper.findAll("input[type='checkbox']");
    expect(boxes).toHaveLength(1);
    expect(wrapper.text()).not.toMatch(/试用|成年人|CONTROLLED PILOT|privacy-notice-v2/);
    await boxes[0].setValue(true);
    expect(consentButton.attributes("disabled")).toBeUndefined();

    await wrapper.get("form").trigger("submit");
    expect(wrapper.emitted("consent")).toHaveLength(1);
  });

  it("surfaces access failures as friendly guidance inside the consent view", () => {
    const wrapper = mountGate({
      policy,
      status: awaitingConsent,
      errorMessage: "invalid_access_token"
    });

    expect(wrapper.get("[role='alert']").text()).toContain("登录状态无效或已失效");
    expect(wrapper.get("[role='alert']").text()).not.toContain(
      "invalid_access_token"
    );
  });

  it("shows the learning workspace after student consent is active", () => {
    const wrapper = mountGate({
      policy,
      status: { ...awaitingConsent, current_consent_granted: true }
    });

    expect(wrapper.get("[data-test='workspace']").text()).toBe("学习工作区");
    expect(wrapper.text()).not.toContain("学习与探索");
    const withdraw = wrapper.get("[data-action='withdraw-and-delete']");
    expect(withdraw.classes()).toContain("session-danger-action");
  });

  it("translates internal role codes into user-facing Chinese labels", () => {
    const wrapper = mountGate({
      policy,
      status: {
        ...awaitingConsent,
        roles: ["content_previewer", "student"],
        current_consent_granted: true
      }
    });

    expect(wrapper.text()).toContain("当前身份：内容预览员、学习者");
    expect(wrapper.text()).not.toContain("content_previewer");
  });

  it("lets teachers enter their workspace without a consent detour", () => {
    const wrapper = mountGate({
      policy,
      status: {
        roles: ["teacher"],
        current_consent_granted: false,
        latest_consent_decision: null,
        deletion_request_status: null
      }
    });

    expect(wrapper.find("[data-test='workspace']").exists()).toBe(true);
    expect(wrapper.find("form").exists()).toBe(false);
  });
});
