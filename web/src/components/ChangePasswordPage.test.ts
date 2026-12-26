import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import * as api from "../api";
import ChangePasswordPage from "./ChangePasswordPage.vue";

vi.mock("../api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api")>();
  return {
    ...actual,
    changePassword: vi.fn()
  };
});

const mockedApi = vi.mocked(api, { partial: true });

describe("ChangePasswordPage", () => {
  it("explains weak passwords and never submits them", async () => {
    mockedApi.changePassword = vi.fn();
    const wrapper = mount(ChangePasswordPage, { props: { accessToken: "tok" } });
    await wrapper.get("#cp-current").setValue("OldPass4!");
    await wrapper.get("#cp-new").setValue("aaaaaaaa");
    await wrapper.get("#cp-confirm").setValue("aaaaaaaa");
    expect(wrapper.get('button[type="submit"]').attributes("disabled")).toBeDefined();
    expect(wrapper.text()).toContain("密码必须包含大写字母、数字、特殊字符");
    await wrapper.get("form").trigger("submit.prevent");
    expect(mockedApi.changePassword).not.toHaveBeenCalled();
    wrapper.unmount();
  });

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("calls changePassword with credentials and emits done on success", async () => {
    vi.useFakeTimers();
    mockedApi.changePassword = vi.fn().mockResolvedValue(undefined);
    const wrapper = mount(ChangePasswordPage, {
      props: { accessToken: "tok" }
    });
    await wrapper.find("#cp-current").setValue("OldPass4!");
    await wrapper.find("#cp-new").setValue("N3w!Secret9");
    await wrapper.find("#cp-confirm").setValue("N3w!Secret9");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    await vi.advanceTimersByTimeAsync(1300);
    expect(mockedApi.changePassword).toHaveBeenCalledWith(
      "tok",
      "OldPass4!",
      "N3w!Secret9"
    );
    expect(wrapper.emitted("done")).toBeTruthy();
    vi.useRealTimers();
  });

  it("shows error and does not emit done when current password is wrong", async () => {
    mockedApi.changePassword = vi.fn().mockRejectedValue(
      new api.ApiError(400, "current_password_mismatch", {})
    );
    const wrapper = mount(ChangePasswordPage, {
      props: { accessToken: "tok" }
    });
    await wrapper.find("#cp-current").setValue("Wrong1!");
    await wrapper.find("#cp-new").setValue("N3w!Secret9");
    await wrapper.find("#cp-confirm").setValue("N3w!Secret9");
    await wrapper.find("form").trigger("submit.prevent");
    await flushPromises();
    expect(wrapper.text()).toContain("当前密码不正确");
    expect(wrapper.emitted("done")).toBeFalsy();
  });

  it("shows the new-password field reason returned with 422", async () => {
    mockedApi.changePassword = vi.fn().mockRejectedValue(new api.ApiError(422, "request_validation_error", {
      validation_issues: [{ loc: ["body", "new_password"], msg: "Value error, 密码必须包含特殊字符" }]
    }));
    const wrapper = mount(ChangePasswordPage, { props: { accessToken: "tok" } });
    await wrapper.get("#cp-current").setValue("OldPass4!");
    await wrapper.get("#cp-new").setValue("N3w!Secret9");
    await wrapper.get("#cp-confirm").setValue("N3w!Secret9");
    await wrapper.get("form").trigger("submit.prevent");
    await flushPromises();
    expect(wrapper.get('[role="alert"]:not(#cp-password-error)').text()).toBe("密码必须包含特殊字符");
    expect(wrapper.text()).not.toContain("修改失败（422）");
    wrapper.unmount();
  });

  it("disables submit until both new passwords match", async () => {
    vi.useFakeTimers();
    mockedApi.changePassword = vi.fn().mockResolvedValue(undefined);
    const wrapper = mount(ChangePasswordPage, {
      props: { accessToken: "tok" }
    });
    await wrapper.find("#cp-current").setValue("OldPass4!");
    await wrapper.find("#cp-new").setValue("N3w!Secret9");
    await wrapper.find("#cp-confirm").setValue("Different9!");
    const submit = wrapper.find('button[type="submit"]');
    expect((submit.element as HTMLButtonElement).disabled).toBe(true);
  });

  it("emits cancel from the back button", async () => {
    const wrapper = mount(ChangePasswordPage, {
      props: { accessToken: "tok" }
    });
    await wrapper.findAll("button").at(-1)!.trigger("click");
    expect(wrapper.emitted("cancel")).toBeTruthy();
  });
});
