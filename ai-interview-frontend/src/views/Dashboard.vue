<script setup lang="ts">
import { ref, onMounted, computed, watch, onBeforeUnmount } from 'vue';
import { useRouter } from 'vue-router';
import {
  ElMessage, ElRow, ElCol, ElInput, ElSelect, ElOption, ElButton,
  ElEmpty, ElTooltip, ElSwitch, ElSkeleton, ElSkeletonItem,
} from 'element-plus';
import { Search, ArrowRight, ArrowLeft, Document, VideoCamera, Aim, Histogram } from '@element-plus/icons-vue';
import { useJobStore } from '@/store/modules/job';
import { useAuthStore } from '@/store/modules/auth';
import { getResumeListApi, type ResumeItem } from '@/api/modules/resume';
import { startInterviewApi, type StartInterviewData, checkUnfinishedInterviewApi } from '@/api/modules/interview';

const router = useRouter();
const jobStore = useJobStore();
const authStore = useAuthStore();

function greeting(): string {
  const h = new Date().getHours();
  if (h < 6) return '夜深了';
  if (h < 12) return '早上好';
  if (h < 14) return '中午好';
  if (h < 18) return '下午好';
  return '晚上好';
}

// =====================================================================
// Stepper state
// =====================================================================
const STEP_KEY = 'ifaceoff.dashboard.step';
const SELECTION_KEY = 'ifaceoff.dashboard.selection';
type Step = 'select' | 'configure';
const currentStep = ref<Step>((localStorage.getItem(STEP_KEY) as Step) || 'select');

const selectedIndustryId = ref<number | 'all'>('all');
const selectedJobId = ref<number | undefined>(undefined);
const industryKeyword = ref('');

// Configuration state
const selectedResumeId = ref<number | undefined>(undefined);
const questionCount = ref<number>(5);
const recordingEnabled = ref(false);

// Restored from localStorage
type Selection = {
  industryId: number | 'all';
  jobId?: number;
  resumeId?: number;
  questionCount: number;
  recordingEnabled: boolean;
};
function loadSelection(): Partial<Selection> {
  try { return JSON.parse(localStorage.getItem(SELECTION_KEY) || '{}') || {}; } catch { return {}; }
}
function saveSelection() {
  const data: Selection = {
    industryId: selectedIndustryId.value,
    jobId: selectedJobId.value,
    resumeId: selectedResumeId.value,
    questionCount: questionCount.value,
    recordingEnabled: recordingEnabled.value,
  };
  localStorage.setItem(SELECTION_KEY, JSON.stringify(data));
  localStorage.setItem(STEP_KEY, currentStep.value);
}

const _initial = loadSelection();
if (_initial.industryId !== undefined) selectedIndustryId.value = _initial.industryId;
if (_initial.jobId !== undefined) selectedJobId.value = _initial.jobId;
if (_initial.resumeId !== undefined) selectedResumeId.value = _initial.resumeId;
if (_initial.questionCount !== undefined) questionCount.value = _initial.questionCount;
if (_initial.recordingEnabled !== undefined) recordingEnabled.value = _initial.recordingEnabled;

watch([selectedIndustryId, selectedJobId, selectedResumeId, questionCount, recordingEnabled, currentStep], saveSelection, { deep: true });

// =====================================================================
// Data loading
// =====================================================================
const isStarting = ref(false);
const resumes = ref<ResumeItem[]>([]);
const isLoadingResumes = ref(false);
const hasNoResume = computed(() => !isLoadingResumes.value && resumes.value.length === 0);

// In-flight unfinished session to surface a "Continue" card
const unfinishedSession = ref<{ id: string; job_position: string; started_at?: string } | null>(null);
const isCheckingUnfinished = ref(false);

const fetchResumes = async () => {
  isLoadingResumes.value = true;
  try {
    const response = await getResumeListApi({ page: 1, page_size: 20 });
    resumes.value = response.results || [];
    // 如果之前存的简历不在当前列表里，清掉
    if (selectedResumeId.value && !resumes.value.some(r => r.id === selectedResumeId.value)) {
      selectedResumeId.value = undefined;
    }
    // 默认选第一个
    if (!selectedResumeId.value && resumes.value.length > 0) {
      selectedResumeId.value = resumes.value[0].id;
    }
  } catch {
    ElMessage.error('简历列表加载失败');
  } finally {
    isLoadingResumes.value = false;
  }
};

const checkUnfinished = async () => {
  isCheckingUnfinished.value = true;
  try {
    const res = await checkUnfinishedInterviewApi();
    if (res.has_unfinished && res.session_id) {
      unfinishedSession.value = { id: res.session_id, job_position: res.job_position };
    } else {
      unfinishedSession.value = null;
    }
  } catch { /* 静默 */ } finally {
    isCheckingUnfinished.value = false;
  }
};

onMounted(async () => {
  await Promise.all([
    jobStore.fetchIndustries(),
    checkUnfinished(),
    fetchResumes(),
  ]);
});

// =====================================================================
// Computed
// =====================================================================
const INDUSTRY_ICONS: Record<string, string> = {
  '互联网': '💻', 'IT': '💻', '软件': '💻',
  '金融': '🏦', '银行': '🏦', '证券': '💹',
  '教育': '📚', '培训': '🎓',
  '医疗': '🏥', '医药': '💊',
  '设计': '🎨',
  '市场': '📈', '营销': '📣',
  '制造': '🏭',
  '咨询': '💼',
  '传媒': '🎬',
  '游戏': '🎮',
};
function industryIcon(name: string): string {
  for (const key of Object.keys(INDUSTRY_ICONS)) {
    if (name.includes(key)) return INDUSTRY_ICONS[key];
  }
  return '✨';
}

const filteredIndustries = computed(() => {
  const kw = industryKeyword.value.trim().toLowerCase();
  if (!kw) return jobStore.industriesWithJobs;
  return jobStore.industriesWithJobs.filter(i =>
    i.name.toLowerCase().includes(kw)
    || (i.description || '').toLowerCase().includes(kw)
    || i.job_positions.some(j => j.name.toLowerCase().includes(kw))
  );
});

const filteredJobs = computed(() => {
  const list = selectedIndustryId.value === 'all'
    ? jobStore.industriesWithJobs.flatMap(i => i.job_positions)
    : (jobStore.industriesWithJobs.find(i => i.id === selectedIndustryId.value)?.job_positions || []);
  const kw = industryKeyword.value.trim().toLowerCase();
  if (!kw) return list;
  return list.filter(j => j.name.toLowerCase().includes(kw));
});

const selectedJob = computed(() => {
  for (const ind of jobStore.industriesWithJobs) {
    const found = ind.job_positions.find(j => j.id === selectedJobId.value);
    if (found) return { ...found, industryName: ind.name };
  }
  return null;
});

watch(filteredJobs, (newJobs) => {
  if (selectedJobId.value && !newJobs.some(j => j.id === selectedJobId.value)) {
    selectedJobId.value = undefined;
  }
});

const selectedResume = computed(() =>
  resumes.value.find(r => r.id === selectedResumeId.value) || null
);

// =====================================================================
// Question count presets
// =====================================================================
interface QPreset { value: number; label: string; eta: string; tag: string; }
const Q_PRESETS: QPreset[] = [
  { value: 3, label: '快测', eta: '约 5 分钟', tag: '快速热身' },
  { value: 5, label: '标准', eta: '约 10 分钟', tag: '推荐', default: true } as QPreset,
  { value: 8, label: '深度', eta: '约 18 分钟', tag: '深入提问' },
  { value: 10, label: '完整', eta: '约 25 分钟', tag: '完整流程' },
];
const Q_PRESETS_FIXED = Q_PRESETS.map(p => ({ ...p }));

// =====================================================================
// Actions
// =====================================================================
const goConfigure = () => {
  if (!selectedJobId.value) {
    ElMessage.warning('请先选择一个岗位');
    return;
  }
  currentStep.value = 'configure';
};

const goBack = () => {
  currentStep.value = 'select';
};

const handleStartInterview = async () => {
  if (!selectedJob.value) return;
  isStarting.value = true;
  try {
    const payload: StartInterviewData = {
      job_position: selectedJob.value.name,
      question_count: questionCount.value,
      recording_enabled: recordingEnabled.value,
    };
    if (selectedResumeId.value) payload.resume_id = selectedResumeId.value;

    const session = await startInterviewApi(payload);
    ElMessage.success('面试已开启，正在进入房间...');
    currentStep.value = 'select'; // 重置 step
    router.push({ name: 'InterviewRoom', params: { id: session.id } });
  } catch {
    /* error already toasted */
  } finally {
    isStarting.value = false;
  }
};

const continueUnfinished = () => {
  if (!unfinishedSession.value) return;
  router.push({ name: 'InterviewRoom', params: { id: unfinishedSession.value.id } });
};

const dismissUnfinished = () => {
  unfinishedSession.value = null;
  // 后端仍然有记录，下次访问会再出现；用户可在历史页正式取消
};

const goResumeCenter = () => {
  router.push({ name: 'ResumeManagement' });
};

onBeforeUnmount(() => {
  // saveSelection 已经在 watcher 里了
});
</script>

<template>
  <div class="dashboard-shell">
    <!-- 顶部：欢迎 + 步骤指示 -->
    <div class="dashboard-intro">
      <div class="intro-text">
        <p class="intro-kicker">AI Mock Interview</p>
        <h1>{{ greeting() }}, {{ authStore.username || '同学' }}</h1>
        <p class="intro-copy">三步走完一场真实模拟面试 — 选岗位、配置参数、开练。</p>
      </div>
      <div class="intro-meta">
        <div class="intro-meta-item">
          <span class="meta-label">可选行业</span>
          <strong>{{ jobStore.industriesWithJobs.length || 0 }}</strong>
        </div>
        <div class="intro-meta-item">
          <span class="meta-label">可选岗位</span>
          <strong>{{ jobStore.industriesWithJobs.reduce((acc, i) => acc + i.job_positions.length, 0) }}</strong>
        </div>
      </div>
    </div>

    <!-- 未完成的面试（顶部 CTA） -->
    <Transition name="slide-down">
      <div v-if="unfinishedSession" class="resume-card accent-card--success">
        <div class="resume-card__icon">
          <el-icon :size="28"><Aim /></el-icon>
        </div>
        <div class="resume-card__body">
          <h4>检测到您有一场未完成的面试</h4>
          <p>岗位：<strong>{{ unfinishedSession.job_position }}</strong></p>
        </div>
        <div class="resume-card__actions">
          <el-button text @click="dismissUnfinished">稍后</el-button>
          <el-button type="primary" @click="continueUnfinished">继续面试 →</el-button>
        </div>
      </div>
    </Transition>

    <!-- 步骤指示器 -->
    <div class="stepper">
      <div :class="['step', { active: currentStep === 'select', done: selectedJobId }]">
        <div class="step-circle">1</div>
        <div class="step-text">
          <strong>选择岗位</strong>
          <span>{{ selectedJob?.name || '从行业与岗位中挑选' }}</span>
        </div>
      </div>
      <div class="step-line" :class="{ active: !!selectedJobId }"></div>
      <div :class="['step', { active: currentStep === 'configure' }]">
        <div class="step-circle">2</div>
        <div class="step-text">
          <strong>配置面试</strong>
          <span>{{ questionCount }} 题 · {{ selectedResume?.title || '未选简历' }} · {{ recordingEnabled ? '录像开' : '录像关' }}</span>
        </div>
      </div>
    </div>

    <!-- 步骤 1：选岗位 -->
    <Transition name="step-fade" mode="out-in">
      <div v-if="currentStep === 'select'" key="select" class="step-panel">
        <div class="panel">
          <div class="panel-header">
            <div>
              <p class="panel-kicker">Step 1</p>
              <h3>今天想练哪个方向？</h3>
            </div>
            <div class="panel-tools">
              <el-input v-model="industryKeyword" placeholder="搜索行业 / 岗位 ..." clearable size="default" class="panel-search">
                <template #prefix><el-icon><Search /></el-icon></template>
              </el-input>
            </div>
          </div>

          <div class="panel-body">
            <!-- 行业卡片网格 -->
            <p class="block-label">按行业</p>
            <div v-if="jobStore.isLoading && !jobStore.industriesWithJobs.length" class="industry-skeleton">
              <el-skeleton v-for="i in 6" :key="i" :rows="0" animated style="width: 140px; height: 110px; border-radius: 18px;" />
            </div>
            <div v-else class="industry-grid">
              <button
                type="button"
                :class="['industry-card', { active: selectedIndustryId === 'all' }]"
                @click="selectedIndustryId = 'all'"
              >
                <span class="industry-emoji">🌐</span>
                <strong>全部行业</strong>
                <span class="industry-count">{{ jobStore.industriesWithJobs.reduce((a, i) => a + i.job_positions.length, 0) }} 个岗位</span>
              </button>
              <button
                v-for="ind in filteredIndustries"
                :key="ind.id"
                type="button"
                :class="['industry-card', { active: selectedIndustryId === ind.id }]"
                @click="selectedIndustryId = ind.id"
              >
                <span class="industry-emoji">{{ industryIcon(ind.name) }}</span>
                <strong>{{ ind.name }}</strong>
                <span class="industry-count">{{ ind.job_positions.length }} 个岗位</span>
              </button>
            </div>
            <el-empty v-if="!jobStore.isLoading && !filteredIndustries.length" description="未找到匹配的行业或岗位" />

            <!-- 岗位卡片网格 -->
            <p class="block-label" v-if="filteredJobs.length">该方向下的岗位</p>
            <div class="job-grid">
              <button
                v-for="job in filteredJobs"
                :key="job.id"
                type="button"
                :class="['job-card', { active: selectedJobId === job.id }]"
                @click="selectedJobId = job.id"
              >
                <!-- icon_svg 是 admin 控制的 SVG；用 sanitize-html 走 DOMPurify 兜底 -->
                <div class="job-icon" v-sanitize-html="job.icon_svg || '💼'"></div>
                <div class="job-body">
                  <strong class="job-name">{{ job.name }}</strong>
                  <p class="job-desc">{{ job.description }}</p>
                </div>
                <span class="job-check"><el-icon><Aim /></el-icon></span>
              </button>
            </div>
            <el-empty v-if="!filteredJobs.length && !jobStore.isLoading" description="该行业下暂无岗位" />
          </div>

          <div class="panel-footer">
            <div class="footer-info">
              <template v-if="selectedJob">
                已选 <strong>{{ selectedJob.name }}</strong>
                <span class="footer-tag">{{ selectedJob.industryName }}</span>
              </template>
              <template v-else>
                <span class="footer-placeholder">点击岗位卡片即可选择</span>
              </template>
            </div>
            <el-button type="primary" size="large" :disabled="!selectedJobId" @click="goConfigure">
              下一步：配置面试 <el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
          </div>
        </div>
      </div>

      <!-- 步骤 2：配置面试 -->
      <div v-else key="configure" class="step-panel">
        <div class="panel">
          <div class="panel-header">
            <div>
              <p class="panel-kicker">Step 2 · 已选岗位</p>
              <h3>{{ selectedJob?.name }}</h3>
              <span class="footer-tag">{{ selectedJob?.industryName }}</span>
            </div>
            <el-button text @click="goBack">
              <el-icon><ArrowLeft /></el-icon> 重新选择
            </el-button>
          </div>

          <div class="panel-body configure-grid">
            <!-- 简历 -->
            <section class="cfg-card">
              <div class="cfg-card-head">
                <el-icon :size="20" class="cfg-icon"><Document /></el-icon>
                <div>
                  <h4>简历</h4>
                  <p>AI 会结合简历经历提问，更贴近真实</p>
                </div>
              </div>
              <el-select
                v-model="selectedResumeId"
                placeholder="选择一份简历（可选）"
                size="large"
                class="cfg-select"
                :loading="isLoadingResumes"
                :disabled="isLoadingResumes"
              >
                <el-option
                  v-for="r in resumes"
                  :key="r.id"
                  :label="r.title"
                  :value="r.id"
                />
              </el-select>
              <div v-if="hasNoResume" class="cfg-empty">
                还没有简历，<el-button type="primary" link @click="goResumeCenter">前往简历中心创建 →</el-button>
              </div>
            </section>

            <!-- 题量 -->
            <section class="cfg-card">
              <div class="cfg-card-head">
                <el-icon :size="20" class="cfg-icon"><Histogram /></el-icon>
                <div>
                  <h4>题目数量</h4>
                  <p>选个合适的节奏开始</p>
                </div>
              </div>
              <div class="q-presets">
                <button
                  v-for="p in Q_PRESETS_FIXED"
                  :key="p.value"
                  type="button"
                  :class="['q-preset', { active: questionCount === p.value }]"
                  @click="questionCount = p.value"
                >
                  <span class="q-value">{{ p.value }}<small>题</small></span>
                  <span class="q-label">{{ p.label }}</span>
                  <span class="q-eta">{{ p.eta }}</span>
                  <span v-if="p.tag" class="q-tag">{{ p.tag }}</span>
                </button>
              </div>
            </section>

            <!-- 录像 -->
            <section class="cfg-card">
              <div class="cfg-card-head">
                <el-icon :size="20" class="cfg-icon"><VideoCamera /></el-icon>
                <div>
                  <h4>面试录像（可选）</h4>
                  <p>录制后可回看自己的表现</p>
                </div>
              </div>
              <div class="recording-toggle">
                <el-switch
                  v-model="recordingEnabled"
                  active-text="开启录像"
                  inactive-text="不开启"
                  inline-prompt
                  size="large"
                />
              </div>
              <div class="recording-trust">
                <div class="trust-item">🔒 仅本人可见</div>
                <div class="trust-item">📦 报告页可随时删除</div>
                <div class="trust-item">🎬 视频与音频分开存储</div>
              </div>
            </section>
          </div>

          <div class="panel-footer">
            <div class="footer-info">
              <span class="footer-placeholder">所有配置会自动保存，下次继续使用</span>
            </div>
            <div class="footer-cta">
              <el-button size="large" @click="goBack">
                <el-icon><ArrowLeft /></el-icon> 上一步
              </el-button>
              <el-button
                type="primary"
                size="large"
                :loading="isStarting"
                @click="handleStartInterview"
              >
                {{ isStarting ? '正在开启...' : '开始面试' }}
                <el-icon class="el-icon--right"><ArrowRight /></el-icon>
              </el-button>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </div>
</template>

<script lang="ts">
export default { name: 'Dashboard' };
</script>

<style scoped>
/* ====================================================================
   Layout shell
   ==================================================================== */
.dashboard-shell {
  min-height: calc(100vh - 60px);
  padding: 24px;
  background:
    radial-gradient(circle at 8% 0%, rgba(76, 146, 255, 0.14), transparent 28%),
    radial-gradient(circle at 92% 6%, rgba(26, 188, 156, 0.12), transparent 24%),
    radial-gradient(circle at 50% 100%, rgba(108, 92, 231, 0.08), transparent 35%),
    linear-gradient(180deg, #f7faff 0%, #f2f5fb 100%);
}

.dashboard-intro {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 18px;
  padding: 26px 30px;
  border: 1px solid rgba(187, 202, 231, 0.6);
  border-radius: 28px;
  background: rgba(255, 255, 255, 0.82);
  box-shadow: 0 18px 45px rgba(57, 84, 126, 0.08);
  backdrop-filter: blur(14px);
}

.intro-kicker,
.panel-kicker {
  margin: 0 0 6px;
  color: #5d7bb0;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
}

.dashboard-intro h1 {
  margin: 0 0 8px;
  color: #1d2a44;
  font-size: 28px;
  line-height: 1.2;
}

.intro-copy {
  margin: 0;
  max-width: 720px;
  color: #60708f;
  line-height: 1.65;
}

.intro-meta {
  display: flex;
  gap: 12px;
}

.intro-meta-item {
  min-width: 110px;
  padding: 14px 16px;
  border-radius: 18px;
  background: linear-gradient(135deg, #eff5ff 0%, #ffffff 100%);
  border: 1px solid #dbe7fb;
}

.meta-label {
  display: block;
  margin-bottom: 6px;
  color: #7c8ca8;
  font-size: 12px;
}

.intro-meta-item strong {
  color: #1c2d52;
  font-size: 22px;
  font-variant-numeric: tabular-nums;
}

/* ====================================================================
   Unfinished session resume card
   ==================================================================== */
.resume-card {
  display: flex;
  align-items: center;
  gap: 18px;
  margin-bottom: 20px;
  padding: 18px 22px;
  border-radius: 22px;
  border: 1px solid #b6e5c8;
  background: linear-gradient(135deg, #ecfaf2 0%, #f6fcf9 100%);
  box-shadow: 0 14px 30px rgba(34, 162, 99, 0.12);
}

.resume-card__icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 56px;
  height: 56px;
  border-radius: 18px;
  background: linear-gradient(135deg, #34c47a 0%, #6cd99e 100%);
  color: #fff;
  flex-shrink: 0;
}

.resume-card__body {
  flex-grow: 1;
}

.resume-card__body h4 {
  margin: 0 0 4px;
  font-size: 17px;
  color: #1c4a35;
}

.resume-card__body p {
  margin: 0;
  font-size: 14px;
  color: #3f7a5d;
}

.resume-card__body strong {
  color: #1c4a35;
}

.resume-card__actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

/* ====================================================================
   Stepper
   ==================================================================== */
.stepper {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 20px;
  padding: 16px 22px;
  border-radius: 20px;
  background: rgba(255, 255, 255, 0.7);
  border: 1px solid rgba(203, 214, 232, 0.85);
  backdrop-filter: blur(10px);
}

.step {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 1;
  transition: opacity 0.22s ease;
}

.step-circle {
  width: 32px;
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #e8eef8;
  color: #6e7d97;
  font-weight: 700;
  font-size: 14px;
  transition: all 0.22s ease;
}

.step.active .step-circle {
  background: linear-gradient(135deg, #255fd2 0%, #5f9bff 100%);
  color: #fff;
  box-shadow: 0 6px 14px rgba(38, 99, 213, 0.35);
}

.step.done .step-circle {
  background: #d3e8ff;
  color: #255fd2;
}

.step-text {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}

.step-text strong {
  font-size: 14px;
  color: #1d2a44;
}

.step.active .step-text strong {
  color: #255fd2;
}

.step-text span {
  font-size: 12px;
  color: #7c8ca8;
}

.step-line {
  flex: 0.4;
  height: 2px;
  background: #e8eef8;
  border-radius: 2px;
  transition: background 0.22s ease;
}

.step-line.active {
  background: linear-gradient(90deg, #5f9bff, #b3d2ff);
}

/* ====================================================================
   Panel
   ==================================================================== */
.step-panel {
  display: block;
}

.panel {
  border: 1px solid rgba(203, 214, 232, 0.85);
  border-radius: 28px;
  background: rgba(255, 255, 255, 0.92);
  box-shadow: 0 24px 50px rgba(45, 70, 115, 0.08);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.panel-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 22px 26px 16px;
  border-bottom: 1px solid rgba(225, 232, 244, 0.9);
}

.panel-header h3 {
  margin: 0 0 4px;
  color: #1b2b4b;
  font-size: 22px;
  font-weight: 700;
}

.panel-tools {
  min-width: 260px;
}

.panel-search :deep(.el-input__wrapper) {
  border-radius: 999px;
  background: #f4f7fc;
}

.panel-body {
  padding: 22px 26px;
}

.block-label {
  margin: 0 0 12px;
  font-size: 13px;
  font-weight: 600;
  color: #5d7bb0;
  letter-spacing: 0.04em;
}

.block-label:not(:first-child) {
  margin-top: 24px;
}

/* ====================================================================
   Industry grid
   ==================================================================== */
.industry-skeleton {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 12px;
}

.industry-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: 12px;
}

.industry-card {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 18px 16px 14px;
  border: 1px solid #dde6f4;
  border-radius: 20px;
  background: linear-gradient(180deg, #ffffff 0%, #f9fbff 100%);
  cursor: pointer;
  text-align: left;
  transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease, background 0.22s ease;
  font-family: inherit;
}

.industry-card:hover {
  transform: translateY(-2px);
  border-color: #9ab8f2;
  box-shadow: 0 18px 30px rgba(61, 95, 153, 0.1);
}

.industry-card.active {
  border-color: #5f8fe7;
  background: linear-gradient(135deg, #edf4ff 0%, #dce9ff 100%);
  box-shadow: 0 14px 26px rgba(95, 143, 231, 0.18);
}

.industry-emoji {
  font-size: 32px;
  line-height: 1;
}

.industry-card strong {
  font-size: 15px;
  color: #1f3152;
}

.industry-count {
  font-size: 12px;
  color: #6f7d94;
}

/* ====================================================================
   Job grid (cards with icon + ✓)
   ==================================================================== */
.job-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 14px;
}

.job-card {
  position: relative;
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 18px 18px 18px 16px;
  border: 1px solid #dde6f4;
  border-radius: 20px;
  background: linear-gradient(180deg, #ffffff 0%, #f9fbff 100%);
  cursor: pointer;
  text-align: left;
  transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease, background 0.22s ease;
  font-family: inherit;
  overflow: hidden;
}

.job-card::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: 20px;
  box-shadow: inset 0 0 0 0 rgba(95, 143, 231, 0.35);
  transition: box-shadow 0.22s ease;
  pointer-events: none;
}

.job-card:hover {
  transform: translateY(-2px);
  border-color: #9ab8f2;
  box-shadow: 0 18px 30px rgba(61, 95, 153, 0.08);
}

.job-card.active {
  border-color: #5f8fe7;
  background: linear-gradient(135deg, #f0f7ff 0%, #ffffff 100%);
}

.job-card.active::after {
  box-shadow: inset 0 0 0 2px rgba(95, 143, 231, 0.4);
}

.job-icon {
  width: 44px;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: linear-gradient(135deg, #eef4ff 0%, #f8faff 100%);
  color: #255fd2;
  font-size: 22px;
  flex-shrink: 0;
  border: 1px solid #e1ebfb;
}

.job-card.active .job-icon {
  background: linear-gradient(135deg, #255fd2 0%, #5f9bff 100%);
  color: #fff;
  border-color: transparent;
}

.job-icon :deep(svg) {
  width: 26px;
  height: 26px;
  fill: currentColor;
}

.job-body {
  flex: 1;
  min-width: 0;
}

.job-name {
  display: block;
  font-size: 15px;
  color: #1f3152;
  font-weight: 700;
  margin-bottom: 4px;
}

.job-desc {
  margin: 0;
  font-size: 12px;
  color: #6f7d94;
  line-height: 1.5;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  text-overflow: ellipsis;
}

.job-check {
  position: absolute;
  top: 12px;
  right: 12px;
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: linear-gradient(135deg, #34c47a 0%, #6cd99e 100%);
  color: #fff;
  font-size: 14px;
  font-weight: 700;
  opacity: 0;
  transform: scale(0.6);
  transition: opacity 0.18s ease, transform 0.18s ease;
  box-shadow: 0 4px 10px rgba(34, 162, 99, 0.4);
}

.job-card.active .job-check {
  opacity: 1;
  transform: scale(1);
}

/* ====================================================================
   Footer
   ==================================================================== */
.panel-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 18px 26px;
  border-top: 1px solid rgba(225, 232, 244, 0.9);
  background: linear-gradient(180deg, rgba(247, 250, 255, 0.5) 0%, rgba(255, 255, 255, 0.85) 100%);
}

.footer-info {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  color: #576884;
  flex: 1;
  min-width: 0;
}

.footer-info strong {
  color: #1f3152;
  font-size: 15px;
}

.footer-tag {
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(95, 143, 231, 0.12);
  color: #255fd2;
  font-size: 12px;
  font-weight: 600;
}

.footer-placeholder {
  color: #9aa6bd;
}

.footer-cta {
  display: flex;
  gap: 10px;
}

/* ====================================================================
   Configure step
   ==================================================================== */
.configure-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
  gap: 16px;
}

.cfg-card {
  padding: 22px;
  border: 1px solid #e4ebf8;
  border-radius: 22px;
  background: linear-gradient(180deg, #ffffff 0%, #fafcff 100%);
}

.cfg-card-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  margin-bottom: 16px;
}

.cfg-card-head h4 {
  margin: 0 0 2px;
  font-size: 16px;
  color: #1d2a44;
}

.cfg-card-head p {
  margin: 0;
  font-size: 12px;
  color: #7c8ca8;
}

.cfg-icon {
  color: #255fd2;
  margin-top: 2px;
}

.cfg-select {
  width: 100%;
}

.cfg-select :deep(.el-select__wrapper) {
  border-radius: 14px;
  min-height: 44px;
}

.cfg-empty {
  margin-top: 10px;
  font-size: 13px;
  color: #7c8ca8;
}

.q-presets {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: 10px;
}

.q-preset {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 14px 14px 12px;
  border: 1px solid #dde6f4;
  border-radius: 16px;
  background: #ffffff;
  cursor: pointer;
  text-align: left;
  transition: all 0.22s ease;
  font-family: inherit;
}

.q-preset:hover {
  transform: translateY(-1px);
  border-color: #9ab8f2;
  box-shadow: 0 10px 18px rgba(61, 95, 153, 0.08);
}

.q-preset.active {
  border-color: #5f8fe7;
  background: linear-gradient(135deg, #edf4ff 0%, #dce9ff 100%);
  box-shadow: 0 0 0 3px rgba(95, 143, 231, 0.16);
}

.q-value {
  font-size: 22px;
  font-weight: 700;
  color: #1f3152;
  font-variant-numeric: tabular-nums;
}

.q-value small {
  font-size: 12px;
  font-weight: 500;
  color: #6f7d94;
  margin-left: 2px;
}

.q-label {
  font-size: 14px;
  color: #1f3152;
  font-weight: 600;
}

.q-eta {
  font-size: 11px;
  color: #7c8ca8;
}

.q-tag {
  position: absolute;
  top: 8px;
  right: 8px;
  padding: 2px 8px;
  border-radius: 999px;
  background: linear-gradient(135deg, #ff8a4c 0%, #ffba6e 100%);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
}

.recording-toggle {
  padding: 8px 0 14px;
}

.recording-trust {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.trust-item {
  padding: 5px 10px;
  border-radius: 999px;
  background: #f1f6ff;
  color: #456190;
  font-size: 11px;
}

/* ====================================================================
   Transitions
   ==================================================================== */
.step-fade-enter-active,
.step-fade-leave-active {
  transition: opacity 0.22s ease, transform 0.22s ease;
}
.step-fade-enter-from {
  opacity: 0;
  transform: translateY(8px);
}
.step-fade-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

.slide-down-enter-active,
.slide-down-leave-active {
  transition: opacity 0.28s ease, transform 0.28s ease;
}
.slide-down-enter-from,
.slide-down-leave-to {
  opacity: 0;
  transform: translateY(-12px);
}

/* ====================================================================
   Responsive
   ==================================================================== */
@media (max-width: 1200px) {
  .dashboard-intro {
    flex-direction: column;
    align-items: flex-start;
  }
}

@media (max-width: 768px) {
  .dashboard-shell {
    padding: 16px;
  }

  .dashboard-intro {
    padding: 22px 20px;
  }

  .dashboard-intro h1 {
    font-size: 22px;
  }

  .intro-meta {
    width: 100%;
  }

  .intro-meta-item {
    flex: 1;
    min-width: 0;
  }

  .panel-body {
    padding: 18px;
  }

  .step-text span {
    display: none;
  }

  .resume-card {
    flex-direction: column;
    text-align: center;
    gap: 12px;
  }

  .resume-card__actions {
    width: 100%;
    justify-content: center;
  }

  .panel-footer {
    flex-direction: column;
    align-items: stretch;
  }

  .footer-cta {
    width: 100%;
  }

  .footer-cta :deep(.el-button) {
    flex: 1;
  }
}
</style>