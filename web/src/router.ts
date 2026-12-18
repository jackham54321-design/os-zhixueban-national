import {
  createRouter,
  createWebHistory,
  type Router,
  type RouterHistory
} from "vue-router";

import LearningHome from "./components/LearningHome.vue";
import LearningNotFound from "./components/LearningNotFound.vue";
import PublicLearningHome from "./components/PublicLearningHome.vue";
import { revealKnowledgePointHash, waitForKnowledgePointRendered } from "./routeScroll";
import { studioEnabled } from "./motionStudio";

function hashTarget(hash: string): HTMLElement | null {
  try {
    const id = decodeURIComponent(hash.slice(1));
    return hash ? document.getElementById(id) : null;
  }
  catch { return null; }
}

export function createAppRouter(
  history: RouterHistory = createWebHistory(import.meta.env.BASE_URL)
): Router {
  return createRouter({
    history,
    scrollBehavior: async (to, _from, savedPosition) => {
      if (to.name === "knowledge-point") {
        await waitForKnowledgePointRendered(to.fullPath);
        const position = revealKnowledgePointHash(to.hash);
        if (position) return position;
        return { left: 0, top: 0 };
      }
      const target = hashTarget(to.hash);
      if (target) return { el: target };
      return savedPosition ?? { left: 0, top: 0 };
    },
    routes: [
      { path: "/", name: "public-home", component: PublicLearningHome },
      { path: "/welcome", name: "public-welcome", component: PublicLearningHome },
      ...(studioEnabled ? [{ path: "/lab/disk", name: "disk-lens", component: () => import("./components/DiskLens.vue") }] : []),
      { path: "/try/:slug", name: "public-demo", component: () => import("./components/PublicLearningDemo.vue") },
      {
        path: "/learn",
        name: "learning-home",
        component: LearningHome
      },
      {
        path: "/learn/beginner",
        name: "beginner-roadmap",
        component: () => import("./components/BeginnerRoadmap.vue")
      },
      {
        path: "/learn/record",
        name: "learning-record",
        component: () => import("./components/LearningRecord.vue")
      },
      {
        path: "/learn/recheck-assignments",
        name: "recheck-assignments",
        component: () => import("./components/RecheckAssignments.vue")
      },
      {
        path: "/learn/history",
        name: "learning-history",
        component: () => import("./components/LearningHistory.vue")
      },
      {
        path: "/learn/mistakes",
        name: "learning-mistakes",
        component: () => import("./components/LearningMistakes.vue")
      },
      {
        path: "/learn/history/attempt",
        name: "historical-attempt",
        component: () => import("./components/HistoricalAttemptView.vue")
      },
      { path: "/learn/final/:rest(.*)*", name: "final-review", component: LearningNotFound },
      { path: "/learn/408/:rest(.*)*", name: "exam-408", component: LearningNotFound },
      { path: "/learn/408/practice", name: "exam-408-training", component: LearningNotFound },
      {
        path: "/learn/stages/:stageId",
        name: "stage-roadmap",
        component: () => import("./components/BeginnerRoadmap.vue")
      },
      {
        path: "/learn/points/:pointId",
        name: "knowledge-point",
        component: () => import("./components/KnowledgePointView.vue")
      },
      {
        path: "/learn/practice/:stageId",
        name: "practice",
        component: () => import("./components/PracticeWorkspace.vue")
      },
      { path: "/:pathMatch(.*)*", name: "not-found", component: LearningNotFound }
    ]
  });
}
