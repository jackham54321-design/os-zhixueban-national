<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, provide, ref, shallowRef, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  ApiError,
  grantPilotConsent,
  loadAccountSession,
  loadLearningOverview,
  loadPilotOnboarding,
  loadSystemState,
  postLogout,
  readStoredPilotToken,
  storePilotToken,
  withdrawPilotConsent,
  type Capabilities,
  type Health,
  type LoginResult,
  type PilotPolicy,
  type PilotStatus,
  type RegisterPayload,
  type RegisterResult
} from "./api";
import StudentWorkspace from "./components/StudentWorkspace.vue";
import StudentRosterGate from "./components/StudentRosterGate.vue";
import TeacherWorkspace from "./components/TeacherWorkspace.vue";
import PilotAccessGate from "./components/PilotAccessGate.vue";
import LoginPage from "./components/LoginPage.vue";
import RegisterPage from "./components/RegisterPage.vue";
import AdminRolePage from "./components/AdminRolePage.vue";
import ChangePasswordPage from "./components/ChangePasswordPage.vue";
import PasswordResetPage from "./components/PasswordResetPage.vue";
import FusionMasthead from "./components/FusionMasthead.vue";
import PageSupplement from "./components/PageSupplement.vue";
import { pageHelpKey, type PageHelpEntry } from "./pageHelp";
import { motionEnabledKey, readUiPreference, uiOwnerKey, useDisclosurePreferences, writeUiPreference } from "./uiPreferences";
import { appLeaveGuards } from "./appLeaveGuard";
import { beforeRouteReload } from "./routeRecovery";
import { clearReaderCheckpointSession } from "./readerCheckpointSession";
import { clearRemediationRecoveryHint } from "./components/remediationRecovery";
import { bindAuthenticatedSession, clearAuthenticatedSession, onSessionExpired } from "./authSession";
import { authenticationErrorMessage } from "./authErrors";
import SessionRecoveryPanel from "./components/SessionRecoveryPanel.vue";
import GlobalCourseAgent from "./components/GlobalCourseAgent.vue";
import { isCpuLesson } from "./scheduleLens";
import { useFreshLayout } from "./uiPreferences";
import { studioEnabled } from "./motionStudio";
import { lessonAgenda, courseAgentContextKey, launchLessonHelp, launchAgentMode,
  type AgentLaunchMode, type AgentLaunchOptions, type AgentPageSlot } from "./courseAgentContext";
import { launchCoach, type Problem } from "./coach";

interface SystemState {
  live: Health;
  ready: Health;
  capabilities: Capabilities;
}

const state = ref<SystemState | null>(null);
const route = useRoute();
const router = useRouter();
const isPublicName = (name: unknown) => ["public-home", "public-welcome", "public-demo", "disk-lens"].includes(String(name));
const publicLearning = computed(() => isPublicName(route?.name));
const freshLayout = useFreshLayout();
const cpuSample = computed(() => freshLayout || route?.name === "public-home" || route?.name === "public-welcome"
  || (route?.name === "public-demo" && route.params.slug === "cpu-scheduling")
  || (route?.name === "knowledge-point" && isCpuLesson(route.params.pointId)));
const appRoot = ref<HTMLElement | null>(null);
const sessionUserId = ref("anonymous");
const sessionValidated = ref(false);
const sessionExpired = ref(false);
const agentEnabled = import.meta.env.VITE_GLOBAL_COURSE_AGENT === "true";
const assistant = ref<{
  readAgenda?: (course: string, version: string) => import("./courseAgentContext").DailyAgenda | null;
  openLessonHelp: (context: import("./api").CheckpointContext, prompt: string) => Promise<boolean>;
  openCoach: (course: string, seed?: Problem) => Promise<boolean>;
  openAgentMode: (course: string, mode: AgentLaunchMode, options?: AgentLaunchOptions) => Promise<boolean>;
}>();
if (agentEnabled) provide(launchAgentMode, async (course, mode, options) =>
  await assistant.value?.openAgentMode(course, mode, options) ?? false);
if (agentEnabled) provide(lessonAgenda,(course,version)=>assistant.value?.readAgenda?.(course,version)??null);
if (agentEnabled) provide(launchLessonHelp, async (context,prompt)=>await assistant.value?.openLessonHelp(context,prompt) ?? false);
if (agentEnabled) provide(launchCoach, async (course,seed) => await assistant.value?.openCoach(course,seed) ?? false);
const agentContext = shallowRef<AgentPageSlot>(null);
const agentDocked = ref(false);
provide(courseAgentContextKey, agentContext);
const recoveryOpen = ref(false);
const recoveryBusy = ref(false);
const recoveryError = ref<string | null>(null);
const recoveryDrafts = ref<Array<{ label: string; text: string }>>([]);
const recoveryButton = ref<HTMLButtonElement | null>(null);
const workspaceRoot = ref<HTMLElement | null>(null);
const homeChecking = ref(false);
const homeCheckError = ref(false);
let homeGeneration = 0;
let sessionGeneration = 0;
const motion = ref(readUiPreference("anonymous", "motion") !== false);
const motionQuery = typeof window.matchMedia === "function" ? window.matchMedia("(prefers-reduced-motion: reduce)") : null;
const reducedMotion = ref(motionQuery?.matches ?? false);
const motionActive = computed(() => motion.value && !reducedMotion.value);
provide(motionEnabledKey, motionActive);
const updateMotion = () => { reducedMotion.value = motionQuery?.matches ?? false; };
motionQuery?.addEventListener("change", updateMotion);
onBeforeUnmount(() => { homeGeneration++; sessionGeneration++; motionQuery?.removeEventListener("change", updateMotion); });
// Older "fresh" and "immersive" preferences both had motion on. The original
// per-owner boolean is sufficient; a system override never changes that choice.
watch(sessionUserId, owner => {
  motion.value = readUiPreference(owner, "motion") !== false;
});
function toggleMotion(): void {
  if (reducedMotion.value) return;
  motion.value = !motion.value;
  writeUiPreference(sessionUserId.value, "motion", motion.value);
}
provide(uiOwnerKey, sessionUserId);
const extraHelp = ref(new Map<symbol, PageHelpEntry[]>());
provide(pageHelpKey, extraHelp);
const supplement = ref<InstanceType<typeof PageSupplement> | null>(null);
const error = ref<string | null>(null);
const loading = ref(true);
const pilotToken = ref(readStoredPilotToken());
const pilotPolicy = ref<PilotPolicy | null>(null);
const pilotStatus = ref<PilotStatus | null>(null);
const pilotError = ref<string | null>(null);
const sessionRestoreError = ref<string | null>(null);
const pilotMessage = ref<string | null>(null);
const pilotLoading = ref(false);
const sessionRoles = ref<string[] | null>(null);
const isStudent = computed(
  () => pilotStatus.value?.roles.includes("student") ?? false
);
const isTeacher = computed(
  () => pilotStatus.value?.roles.includes("teacher") ?? false
);
const isAdmin = computed(
  () => pilotStatus.value?.roles.includes("admin") ?? false
);
// Switching a view is presentation only. Keep the original access gates, account
// checks and draft owners mounted; never infer a permission from a selected tab.
const canLearn = computed(() => isStudent.value && Boolean(pilotStatus.value?.learning_access_allowed ?? pilotStatus.value?.current_consent_granted));
const viewNames = { student: "学习视角", teacher: "教师视角", admin: "系统管理" };
type WorkspaceView = keyof typeof viewNames;
const workspaces = computed<WorkspaceView[]>(() => {
  const choices: WorkspaceView[] = [];
  if (canLearn.value) choices.push("student");
  if (isTeacher.value) choices.push("teacher");
  if (isAdmin.value) choices.push("admin");
  return choices;
});
const selectedView = ref<WorkspaceView>("student");
const currentView = computed(() => workspaces.value.includes(selectedView.value) ? selectedView.value : workspaces.value[0]);
watch(sessionUserId, () => { selectedView.value = "student"; });
watch(() => route?.name, name => {
  if (name !== "learning-home") selectedView.value = "student";
});
async function selectWorkspace(view: WorkspaceView) {
  if (currentView.value === view || !workspaces.value.includes(view)) return;
  const generation = sessionGeneration;
  if (canLearn.value && view !== "student" && route?.name !== "learning-home") {
    // A rejected navigation (e.g. an unsaved exam) keeps the current view.
    const courseId = typeof route?.query.courseId === "string" ? route.query.courseId : undefined;
    if (await router.push({ path: "/learn", query: { courseId } })) return;
    if (route?.name !== "learning-home") return;
  }
  if (generation === sessionGeneration && workspaces.value.includes(view)) selectedView.value = view;
}
const adminView = computed(() => {
  if (pilotStatus.value) return false;
  const roles = sessionRoles.value ?? [];
  return (
    Boolean(pilotToken.value) &&
    roles.includes("admin") &&
    !roles.includes("student") &&
    !roles.includes("teacher")
  );
});
const authMode = ref<"login" | "register" | "password-reset">("login");
const viewMode = ref<"app" | "change-password">("app");
const pageKey = computed(() => JSON.stringify([route?.path ?? "account", route?.query?.courseId ?? "", route?.query?.pathType ?? "", route?.query?.version ?? "", authMode.value, viewMode.value]));
useDisclosurePreferences(appRoot, sessionUserId, pageKey);
const helpEntries = computed<PageHelpEntry[]>(() => Array.from(new Map([
  ...(publicLearning.value ? [
    { title: "体验与课程", text: "三个公开体验无需登录。体验结果不计入正式成绩，进入课程后按账号保存学习记录。" }
  ] : needsPublicAuth.value ? [
    { title: "登录与账号", text: "登录状态仅保存在当前标签页，刷新后可继续；关闭标签页或退出后清除。教师和管理权限由管理员开通。" }
  ] : []),
  ...(canLearn.value && currentView.value !== "student" && !needsPublicAuth.value
    ? [] : Array.from(extraHelp.value.values()).flat())
].map(entry => [entry.title, entry])).values()));
const leaveGuards = new Set<() => boolean>();
provide(appLeaveGuards, leaveGuards);

function confirmAppLeave(): boolean {
  return [...leaveGuards].every(guard => guard());
}
function guardRouteReload(event: Event): void {
  if (!confirmAppLeave()) event.preventDefault();
}
window.addEventListener(beforeRouteReload, guardRouteReload);
onBeforeUnmount(() => window.removeEventListener(beforeRouteReload, guardRouteReload));

function openChangePassword(): void {
  if (confirmAppLeave()) viewMode.value = "change-password";
}
const needsPublicAuth = computed(
  () => !pilotToken.value && !pilotStatus.value
);

const stopSessionObserver = onSessionExpired(() => {
  if (!sessionValidated.value || sessionExpired.value) return;
  recoveryDrafts.value = Array.from(workspaceRoot.value?.querySelectorAll("textarea") ?? [])
    .filter(field => !field.readOnly && field.value.trim())
    .map((field, index) => ({
      label: (field.getAttribute("aria-labelledby") ?? "").split(/\s+/).filter(Boolean)
        .map(id => document.getElementById(id)?.textContent?.trim() ?? "").join(" ")
        || field.labels?.[0]?.textContent?.trim() || `未提交文字 ${index + 1}`,
      text: field.value
    }));
  storePilotToken("", { preserveDrafts: true });
  sessionExpired.value = true;
  sessionValidated.value = false;
  recoveryError.value = null;
  recoveryOpen.value = true;
});
onBeforeUnmount(() => { stopSessionObserver(); clearAuthenticatedSession(); });

function dismissRecovery(): void {
  if (recoveryBusy.value) return;
  recoveryOpen.value = false;
  void nextTick(() => recoveryButton.value?.focus());
}

async function recoverAuthenticated(token: string): Promise<void> {
  if (recoveryBusy.value) return;
  const generation = ++sessionGeneration;
  const originalOwner = sessionUserId.value;
  const originalRoles = pilotStatus.value?.roles ?? sessionRoles.value ?? [];
  const hadLearningAccess = (pilotStatus.value?.learning_access_allowed ??
    pilotStatus.value?.current_consent_granted) === true;
  recoveryBusy.value = true;
  recoveryError.value = null;
  try {
    const session = await loadAccountSession(token);
    const learningRole = session.roles.some(role => role === "student" || role === "teacher");
    if (!learningRole && !session.roles.includes("admin")) throw new Error("当前账号没有可用的系统角色");
    const onboarding = learningRole ? await loadPilotOnboarding(token) : null;
    if (generation !== sessionGeneration || !sessionExpired.value) return;
    const sameUser = session.user_id === originalOwner;
    if (sameUser && (originalRoles.some(role => !session.roles.includes(role)) ||
      (hadLearningAccess && session.roles.includes("student") &&
        !(onboarding?.status.learning_access_allowed ?? onboarding?.status.current_consent_granted)))) {
      throw new Error("账号权限或隐私状态已变化，请退出后重新进入。");
    }
    const courseId = route.query.courseId;
    if (sameUser && typeof courseId === "string" && session.roles.includes("student")) {
      const courses = await loadLearningOverview(token);
      if (generation !== sessionGeneration || !sessionExpired.value) return;
      if (!courses.some(course => course.course_id === courseId)) throw new Error("课程权限已变化，请退出后重新进入。");
    }
    if (!sameUser) {
      resetSession();
      const switchGeneration = sessionGeneration;
      // Remove the previous owner's components and their leave guards before
      // selecting the new account's route.
      await nextTick();
      if (switchGeneration !== sessionGeneration) return;
      await router.replace("/learn");
      if (switchGeneration !== sessionGeneration) return;
    }
    bindAuthenticatedSession(token, session.user_id);
    storePilotToken(token);
    pilotToken.value = token;
    sessionUserId.value = session.user_id;
    sessionRoles.value = session.roles;
    pilotPolicy.value = onboarding?.policy ?? null;
    pilotStatus.value = onboarding?.status ?? null;
    sessionValidated.value = true;
    sessionExpired.value = false;
    recoveryOpen.value = false;
    recoveryDrafts.value = [];
    pilotError.value = null;
    pilotMessage.value = sameUser ? "已重新登录，未提交内容仍保留，请检查后继续。" : "已切换账号。";
  } catch (caught) {
    if (generation === sessionGeneration) recoveryError.value = authenticationErrorMessage(caught);
  } finally {
    if (generation === sessionGeneration || !sessionExpired.value) recoveryBusy.value = false;
  }
}

async function handleAuthenticated(
  token: string,
  result: RegisterResult | LoginResult,
  source: "login" | "register"
): Promise<void> {
  if (sessionExpired.value) { await recoverAuthenticated(token); return; }
  sessionGeneration++;
  sessionRestoreError.value = null;
  if (token !== pilotToken.value) clearReaderCheckpointSession();
  clearRemediationRecoveryHint();
  const roles = result?.roles ?? [];
  sessionUserId.value = result.user_id ?? "anonymous";
  sessionValidated.value = true;
  if (!roles.includes("student") && !roles.includes("teacher")) {
    if (!roles.includes("admin")) {
      resetSession();
      pilotError.value = "当前账号没有可用的系统角色";
      return;
    }
    // 纯管理身份无法访问学习侧端点，直接进入管理控制台。
    storePilotToken(token);
    pilotToken.value = token;
    sessionRoles.value = roles;
    pilotError.value = null;
    pilotMessage.value = source === "register" ? "账号已创建并登录。" : "登录成功。";
    bindAuthenticatedSession(token, sessionUserId.value);
    return;
  }
  await connectPilot(token);
  if (result.email && result.access_token) {
    pilotMessage.value =
      source === "register" ? "账号已创建并登录。" : "登录成功。";
  }
}

function handleLoginAuthenticated(token: string, result: LoginResult): Promise<void> {
  return handleAuthenticated(token, result, "login");
}

function handleRegisterAuthenticated(
  token: string,
  result: RegisterResult
): Promise<void> {
  return handleAuthenticated(token, result, "register");
}

const runtimeChecks = computed(() => {
  if (!state.value) return [];
  const { ready, capabilities } = state.value;
  return [
    {
      label: "API 进程",
      detail: `FastAPI ${state.value.live.version ?? ""}`,
      ok: state.value.live.status === "ok"
    },
    {
      label: "事务数据库",
      detail: capabilities.runtime.database_kind,
      ok: ready.status === "ready"
    },
    {
      label: "内容工作簿",
      detail: capabilities.content.workbook_configured ? "路径已配置" : "等待配置",
      ok: capabilities.content.workbook_exists
    },
    {
      label: "静态资源",
      detail: capabilities.content.assets_configured ? "路径已配置" : "等待配置",
      ok: capabilities.content.assets_exist
    },
    {
      label: "模型网关",
      detail: capabilities.runtime.model_ready
        ? capabilities.runtime.model_provider
        : "已隔离，等待供应商与密钥",
      ok: capabilities.runtime.model_ready,
      expectedPending: true
    },
    {
      label: "账号与隐私",
      detail: capabilities.runtime.security_ready
        ? "认证与同意文档已绑定"
        : "等待生产凭据与最终同意文档",
      ok: capabilities.runtime.security_ready,
      expectedPending: true
    }
  ];
});

async function refresh(): Promise<void> {
  loading.value = true;
  error.value = null;
  try {
    state.value = await loadSystemState();
  } catch (caught) {
    error.value = caught instanceof Error ? caught.message : "无法读取系统状态";
  } finally {
    loading.value = false;
  }
}

function handleSessionRestoreError(caught: unknown): void {
  if (!(caught instanceof ApiError && caught.status === 401)) {
    sessionRestoreError.value = authenticationErrorMessage(caught);
    return;
  }
  storePilotToken("");
  clearReaderCheckpointSession();
  clearRemediationRecoveryHint();
  pilotToken.value = "";
  sessionRoles.value = null;
  pilotPolicy.value = null;
  pilotStatus.value = null;
  sessionValidated.value = false;
  sessionUserId.value = "anonymous";
  sessionRestoreError.value = null;
  pilotError.value = authenticationErrorMessage(caught);
}

function retrySessionRestore(): void {
  if (!pilotLoading.value && pilotToken.value) void restoreStoredSession(pilotToken.value);
}

async function connectPilot(token: string, generation = ++sessionGeneration): Promise<void> {
  storePilotToken(token);
  pilotToken.value = token;
  pilotLoading.value = true;
  pilotError.value = null;
  pilotMessage.value = null;
  try {
    const onboarding = await loadPilotOnboarding(token);
    if (generation !== sessionGeneration || token !== pilotToken.value) return;
    pilotToken.value = token;
    pilotPolicy.value = onboarding.policy;
    pilotStatus.value = onboarding.status;
    sessionRestoreError.value = null;
    bindAuthenticatedSession(token, sessionUserId.value);
  } catch (caught) {
    if (generation !== sessionGeneration || token !== pilotToken.value) return;
    handleSessionRestoreError(caught);
  } finally {
    if (generation === sessionGeneration) pilotLoading.value = false;
  }
}

async function restoreStoredSession(token: string): Promise<void> {
  const generation = ++sessionGeneration;
  pilotLoading.value = true;
  pilotError.value = null;
  try {
    const session = await loadAccountSession(token);
    if (generation !== sessionGeneration || token !== pilotToken.value) return;
    sessionRoles.value = session.roles;
    sessionUserId.value = session.user_id ?? "anonymous";
    sessionValidated.value = true;
    if (
      session.roles.includes("student") ||
      session.roles.includes("teacher")
    ) {
      await connectPilot(token, generation);
      return;
    }
    if (!session.roles.includes("admin")) {
      throw new Error("当前账号没有可用的系统角色");
    }
    storePilotToken(token);
    pilotToken.value = token;
    pilotPolicy.value = null;
    pilotStatus.value = null;
    sessionRestoreError.value = null;
    bindAuthenticatedSession(token, sessionUserId.value);
  } catch (caught) {
    if (generation !== sessionGeneration || token !== pilotToken.value) return;
    handleSessionRestoreError(caught);
  } finally {
    if (generation === sessionGeneration) pilotLoading.value = false;
  }
}

async function confirmPilotConsent(): Promise<void> {
  if (!pilotPolicy.value) return;
  pilotLoading.value = true;
  pilotError.value = null;
  try {
    await grantPilotConsent(pilotToken.value, pilotPolicy.value);
    const onboarding = await loadPilotOnboarding(pilotToken.value);
    pilotStatus.value = onboarding.status;
    pilotMessage.value = onboarding.status.roster_required && !onboarding.status.roster_bound
      ? "隐私说明已确认，请先匹配课程名册。" : "隐私说明已确认，可以进入学习。";
  } catch (caught) {
    pilotError.value = caught instanceof Error ? caught.message : "同意记录失败";
  } finally {
    pilotLoading.value = false;
  }
}

async function refreshRosterStatus(): Promise<void> {
  pilotLoading.value = true;
  try {
    const onboarding = await loadPilotOnboarding(pilotToken.value);
    pilotStatus.value = onboarding.status;
    pilotMessage.value = "名册匹配完成。";
  } catch (caught) {
    pilotError.value = authenticationErrorMessage(caught, "匹配已提交，请刷新状态后继续。");
  } finally {
    pilotLoading.value = false;
  }
}

async function withdraw(): Promise<void> {
  if (!confirmAppLeave()) return;
  if (!window.confirm("提交后将退出登录并登记数据删除请求。确认继续？")) return;
  pilotLoading.value = true;
  pilotError.value = null;
  try {
    const receipt = await withdrawPilotConsent(pilotToken.value);
    resetSession();
    pilotMessage.value = `已撤回；删除请求 ${receipt.deletion_request_id} 已登记。`;
  } catch (caught) {
    pilotError.value = caught instanceof Error ? caught.message : "撤回失败";
  } finally {
    pilotLoading.value = false;
  }
}

function resetSession(): void {
  sessionGeneration++;
  homeGeneration++;
  clearReaderCheckpointSession();
  storePilotToken("");
  clearRemediationRecoveryHint();
  pilotToken.value = "";
  pilotPolicy.value = null;
  pilotStatus.value = null;
  sessionRoles.value = null;
  sessionRestoreError.value = null;
  sessionUserId.value = "anonymous";
  sessionValidated.value = false;
  viewMode.value = "app";
  clearAuthenticatedSession();
  sessionExpired.value = false;
  recoveryOpen.value = false;
  recoveryBusy.value = false;
  recoveryDrafts.value = [];
}

async function signOut(): Promise<void> {
  if (!confirmAppLeave()) return;
  const generation = ++sessionGeneration;
  try {
    await postLogout(pilotToken.value);
  } catch {
    // 服务端吊销失败也执行本地登出。
  }
  if (generation !== sessionGeneration) return;
  resetSession();
  pilotMessage.value = "已退出登录。";
}

function exitToLoginAfterPasswordChange(): void {
  resetSession();
  pilotMessage.value = "密码已修改，请用新密码重新登录。";
}

async function checkHomeSession(): Promise<void> {
  const token = pilotToken.value;
  if (!token || route?.name !== "public-home") return;
  const generation = ++homeGeneration;
  const path = route.fullPath;
  homeChecking.value = true;
  homeCheckError.value = false;
  try {
    const session = await loadAccountSession(token);
    if (generation !== homeGeneration || route.fullPath !== path || token !== pilotToken.value) return;
    if (!session.roles.some(role => ["student", "teacher", "admin"].includes(role))) {
      resetSession();
      return;
    }
    sessionUserId.value = session.user_id;
    sessionRoles.value = session.roles;
    sessionValidated.value = true;
    await router.replace("/learn");
  } catch (caught) {
    if (generation !== homeGeneration || route.fullPath !== path || token !== pilotToken.value) return;
    if (caught instanceof ApiError && caught.status === 401) resetSession();
    else homeCheckError.value = true;
  } finally {
    if (generation === homeGeneration || !pilotToken.value) homeChecking.value = false;
  }
}

onMounted(async () => {
  if (publicLearning.value) { loading.value = false; await checkHomeSession(); return; }
  await refresh();
  if (pilotToken.value) await restoreStoredSession(pilotToken.value);
});
watch(() => route?.fullPath, async (_path, previous) => {
  homeGeneration++;
  homeChecking.value = false;
  homeCheckError.value = false;
  if (route?.name === "public-home") { await checkHomeSession(); return; }
  const wasPublic = previous && router?.resolve(previous).matched.some(record => isPublicName(record.name));
  if (!publicLearning.value && wasPublic) {
    document.title = "操作系统课程智能体";
    await refresh();
    if (pilotToken.value) await restoreStoredSession(pilotToken.value);
  }
});
</script>

<template>
  <div ref="appRoot" class="system-fusion system-cplus" :class="{ 'agent-docked': agentDocked, 'motion-studio': studioEnabled }" :data-motion="motionActive ? 'on' : 'off'">
  <FusionMasthead :has-session="sessionValidated" :cpu-sample="cpuSample"
    :workspace-label="adminView || currentView === 'admin' ? '管理工作台' : currentView === 'teacher' ? '教师工作台' : '我的学习'"
    :motion-enabled="motionActive" :motion-reduced="reducedMotion" @toggle-motion="toggleMotion" />
  <p v-if="homeChecking" class="home-session-state" role="status">正在确认登录状态…</p>
  <div v-else-if="homeCheckError && route?.name === 'public-home'" class="home-session-state" role="status">暂时无法确认登录状态，可先浏览公开内容。<button type="button" @click="checkHomeSession">重试</button></div>
  <section v-if="sessionExpired" class="session-expired-notice" data-session-expired aria-labelledby="session-expired-title">
    <h2 id="session-expired-title">登录状态已失效</h2>
    <p>未提交内容仍保留。请重新登录，再继续使用课程功能。</p>
    <button ref="recoveryButton" type="button" @click="recoveryOpen = true">重新登录</button>
    <button type="button" class="secondary-action" @click="signOut">退出并清除当前账号内容</button>
    <details v-if="recoveryDrafts.length">
      <summary>复制当前页面未提交的文字</summary>
      <label v-for="(draft, index) in recoveryDrafts" :key="index">{{ draft.label }}<textarea :value="draft.text" readonly rows="4" /></label>
    </details>
  </section>
  <SessionRecoveryPanel v-if="recoveryOpen" :busy="recoveryBusy" :error="recoveryError" @authenticated="recoverAuthenticated" @dismiss="dismissRecovery" />
  <div id="system-content" ref="workspaceRoot" tabindex="-1" :inert="sessionExpired">
  <RouterView v-if="publicLearning" />
  <section v-else-if="sessionRestoreError" class="learning-page home-session-state"
    data-session-restore-retry role="status" aria-labelledby="session-restore-title">
    <h2 id="session-restore-title">暂时无法确认登录状态</h2>
    <p>{{ pilotLoading ? '正在重新确认登录状态…' : sessionRestoreError }}</p>
    <p>登录信息和本地草稿已保留，请稍后重试。</p>
    <button type="button" data-action="retry-session" :disabled="pilotLoading" @click="retrySessionRestore">重新确认登录状态</button>
    <button type="button" :disabled="pilotLoading" @click="signOut">退出登录</button>
  </section>
  <LoginPage
    v-else-if="needsPublicAuth && authMode === 'login'"
    :loading="loading"
    :error-message="pilotError"
    :notice="pilotMessage"
    @authenticated="handleLoginAuthenticated"
    @open-register="authMode = 'register'"
    @open-password-reset="authMode = 'password-reset'"
  />
  <RegisterPage
    v-else-if="needsPublicAuth && authMode === 'register'"
    :loading="loading"
    @authenticated="handleRegisterAuthenticated"
    @open-login="authMode = 'login'"
  />
  <PasswordResetPage
    v-else-if="needsPublicAuth && authMode === 'password-reset'"
    @open-login="authMode = 'login'"
  />
  <ChangePasswordPage
    v-else-if="viewMode === 'change-password'"
    :access-token="pilotToken"
    @done="exitToLoginAfterPasswordChange"
    @cancel="viewMode = 'app'"
  />
  <main v-else-if="adminView" class="access-page">
    <header class="session-bar">
      <div>
        <strong>系统管理控制台</strong>
        <span>当前身份：系统管理员</span>
      </div>
      <div class="account-tools">
        <button type="button" class="pw-link" @click="openChangePassword">
          修改密码
        </button>
        <button
          type="button"
          class="danger secondary-action account-danger-action"
          @click="signOut"
        >
          退出登录
        </button>
      </div>
    </header>
    <p v-if="pilotMessage" class="inline-success" role="status">
      {{ pilotMessage }}
    </p>
    <p v-if="pilotError" class="inline-error" role="alert">
      {{ pilotError }}
    </p>
    <AdminRolePage :access-token="pilotToken" />
  </main>
  <PilotAccessGate
    v-else
    :policy="pilotPolicy"
    :status="pilotStatus"
    :loading="pilotLoading"
    :error-message="pilotError"
    :success-message="pilotMessage"
    :runtime-checks="runtimeChecks"
    :system-loading="loading"
    :system-error="error"
    @consent="confirmPilotConsent"
    @withdraw="withdraw"
    @refresh="refresh"
  >
    <template #account-controls><section class="account-tools">
      <button type="button" class="pw-link" @click="openChangePassword">
        修改密码
      </button>
      <button
        type="button"
        class="danger secondary-action account-danger-action"
        @click="signOut"
      >
        退出登录
      </button>
    </section></template>
    <nav v-if="workspaces.length > 1" class="workspace-views" aria-label="切换工作区">
      <button v-for="view in workspaces" :key="view" type="button" :aria-pressed="currentView === view"
        @click="selectWorkspace(view)">{{ viewNames[view] }}</button>
    </nav>
    <AdminRolePage
      v-if="isAdmin"
      :hidden="currentView !== 'admin'"
      :access-token="pilotToken"
    />
    <div v-if="canLearn" class="learner-view" :hidden="currentView !== 'student'">
    <StudentRosterGate
      :access-token="pilotToken"
      :required="pilotStatus?.roster_required === true"
      :bound="pilotStatus?.roster_bound === true"
      @bound="refreshRosterStatus"
    >
      <StudentWorkspace :key="`student:${sessionUserId}`" :access-token="pilotToken" />
    </StudentRosterGate>
    </div>
    <TeacherWorkspace
      v-if="isTeacher"
      :hidden="currentView !== 'teacher'"
      :key="`teacher:${sessionUserId}`"
      :access-token="pilotToken"
    />
  </PilotAccessGate>
  </div>
  <PageSupplement ref="supplement" :page="pageKey" :entries="helpEntries" />
  <GlobalCourseAgent v-if="agentEnabled && sessionValidated && !publicLearning && (isTeacher || (isStudent && (pilotStatus?.learning_access_allowed ?? pilotStatus?.current_consent_granted))) && (!pilotStatus?.roster_required || pilotStatus?.roster_bound)"
    ref="assistant" :key="`agent:${sessionUserId}`" :access-token="pilotToken" :user-id="sessionUserId"
    :context="agentContext" :suspended="sessionExpired || !!sessionRestoreError"
    @dock="agentDocked = $event" />
  </div>
</template>

<style scoped>
.learner-view:not([hidden]) { display: contents; }
.learner-view[hidden], .admin-roles[hidden], .teacher-workspace[hidden] { display: none !important; }
.workspace-views {
  display: grid;
  grid-auto-columns: minmax(0, 1fr);
  grid-auto-flow: column;
  width: min(100%, 420px);
  padding: 4px;
  gap: 4px;
  margin: 14px 0;
  background: var(--tint);
  border-radius: 12px;
}
.workspace-views button {
  min-width: 0;
  min-height: 44px;
  padding: 6px 2px;
  color: var(--ink);
  background: transparent;
  border: none;
  font-size: 14px;
}
.workspace-views button[aria-pressed=true] { background: var(--accent); color: var(--panel); }
@media (min-width: 1100px) {
  .system-fusion.agent-docked { padding-right: 448px; }
}
.account-tools {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.pw-link {
  border: none;
  background: none;
  color: var(--color-text-muted, #64748b);
  cursor: pointer;
  font-size: 13px;
  text-decoration: underline;
}
.pw-link:hover {
  color: var(--color-text, #0f172a);
}
.account-danger-action {
  border-color: #8f321f;
  color: #7f2b1c;
  background: rgba(143, 50, 31, 0.07);
}
.account-danger-action:hover:not(:disabled) {
  border-color: #702115;
  color: #641d13;
  background: rgba(143, 50, 31, 0.13);
}
</style>
