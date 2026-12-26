import type { Component, ComponentPublicInstance } from "vue";
import { mount, type VueWrapper } from "@vue/test-utils";
import { createMemoryHistory } from "vue-router";

import { createAppRouter } from "../router";

export async function mountWithRouter(
  component: Component,
  initialUrl: string,
  props: Record<string, unknown> = {
    accessToken: "token",
    refreshKey: 0
  }
): Promise<VueWrapper<ComponentPublicInstance>> {
  const router = createAppRouter(createMemoryHistory());
  await router.push(initialUrl);
  await router.isReady();
  return mount(component, { props, global: { plugins: [router] } });
}
