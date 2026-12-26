import { createApp } from "vue";
import { createMemoryHistory, createRouter } from "vue-router";

import MemoryModuleSample from "./components/MemoryModuleSample.vue";
import "./style.css";

// Vite's local preview entry is not included in the production build.
const router = createRouter({
  history: createMemoryHistory(),
  routes: [
    { path: "/", redirect: "/learn/408/memory-sample" },
    { path: "/learn/408/memory-sample", name: "memory-module-sample", component: MemoryModuleSample },
    { path: "/learn/408", name: "exam-408", component: { template: "<p>本地样板不包含正式课程。</p>" } }
  ]
});
void router.push("/learn/408/memory-sample").then(() => {
  createApp(MemoryModuleSample).use(router).mount("#memory-sample-preview");
});
