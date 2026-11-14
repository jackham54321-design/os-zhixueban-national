import {
  createRouter,
  createWebHistory,
  type Router,
  type RouterHistory
} from "vue-router";

import BeginnerRoadmap from "./components/BeginnerRoadmap.vue";
import Exam408Workspace from "./components/Exam408Workspace.vue";
import Exam408TrainingWorkspace from "./components/Exam408TrainingWorkspace.vue";
import FinalReviewWorkspace from "./components/FinalReviewWorkspace.vue";
import HistoricalAttemptView from "./components/HistoricalAttemptView.vue";
import LearningHistory from "./components/LearningHistory.vue";
import LearningMistakes from "./components/LearningMistakes.vue";
import KnowledgePointView from "./components/KnowledgePointView.vue";
import PracticeWorkspace from "./components/PracticeWorkspace.vue";
import LearningHome from "./components/LearningHome.vue";
import LearningRecord from "./components/LearningRecord.vue";
import RecheckAssignments from "./components/RecheckAssignments.vue";
import LearningNotFound from "./components/LearningNotFound.vue";
import PublicLearningHome from "./components/PublicLearningHome.vue";
import PublicLearningDemo from "./components/PublicLearningDemo.vue";
import { revealKnowledgePointHash, waitForKnowledgePointRendered } from "./routeScroll";
import { schoolFinalRoutesEnabled } from "./schoolFinalRelease";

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
      if (to.name === "exam-408" && to.hash) return false;
      const target = hashTarget(to.hash);
      if (target) return { el: target };
      return savedPosition ?? { left: 0, top: 0 };
    },
    routes: [
    ...(schoolFinalRoutesEnabled ? [{
      path: "/learn/final/essentials/:topic",
      name: "school-final-essential",
      component: () => import("./components/SchoolFinalEssential.vue")
    }, {
      path: "/learn/final/practice",
      name: "school-final-practice",
      component: () => import("./components/SchoolFinalBankPractice.vue")
    }, {
      path: "/learn/final/scope-review",
      name: "final-review-scope-review",
      component: () => import("./components/FinalReviewScopeReview.vue")
    }, {
      path: "/learn/final/sample",
      name: "final-review-sample",
      component: () => import("./components/FinalReviewSample.vue")
    }, {
      path: "/learn/final/problems/:slug",
      name: "final-review-problem",
      component: () => import("./components/FinalReviewProblem.vue")
    }] : []),
      { path: "/", name: "public-home", component: PublicLearningHome },
      { path: "/welcome", name: "public-welcome", component: PublicLearningHome },
      { path: "/try/:slug", name: "public-demo", component: PublicLearningDemo },
      {
        path: "/learn",
        name: "learning-home",
        component: LearningHome
      },
      {
        path: "/learn/beginner",
        name: "beginner-roadmap",
        component: BeginnerRoadmap
      },
      {
        path: "/learn/record",
        name: "learning-record",
        component: LearningRecord
      },
      {
        path: "/learn/recheck-assignments",
        name: "recheck-assignments",
        component: RecheckAssignments
      },
      {
        path: "/learn/history",
        name: "learning-history",
        component: LearningHistory
      },
      {
        path: "/learn/mistakes",
        name: "learning-mistakes",
        component: LearningMistakes
      },
      {
        path: "/learn/history/attempt",
        name: "historical-attempt",
        component: HistoricalAttemptView
      },
    {
      path: "/learn/final",
      name: "final-review",
      component: FinalReviewWorkspace
    },
    {
      path: "/learn/408",
      name: "exam-408",
      component: Exam408Workspace
    },
    {
      path: "/learn/408/practice",
      name: "exam-408-training",
      component: Exam408TrainingWorkspace
    },
      {
        path: "/learn/408/memory-sample",
        redirect: { path: "/learn", query: {} }
      },
      {
        path: "/learn/stages/:stageId",
        name: "stage-roadmap",
        component: BeginnerRoadmap
      },
      {
        path: "/learn/points/:pointId",
        name: "knowledge-point",
        component: KnowledgePointView
      },
      {
        path: "/learn/practice/:stageId",
        name: "practice",
        component: PracticeWorkspace
      },
      { path: "/:pathMatch(.*)*", name: "not-found", component: LearningNotFound }
    ]
  });
}
