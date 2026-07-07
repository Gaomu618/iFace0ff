<template>
  <div class="interview-room-container min-h-screen p-4 lg:p-8">
    <div class="main-content-grid max-w-screen-2xl mx-auto">
      
      <aside class="left-panel glass-card p-4 flex flex-col gap-4">
        <div class="panel-section-heading">
          <p class="panel-eyebrow">Live Presence</p>
          <h3>实时分析</h3>
        </div>
        <div class="video-container relative aspect-[4/3] bg-gray-200 rounded-lg overflow-hidden shadow-inner">
          <video ref="videoRef" autoplay muted playsinline class="w-full h-full object-cover"></video>
          <div v-if="!modelsLoaded" class="absolute inset-0 flex items-center justify-center bg-black bg-opacity-50 text-white">摄像头加载中...</div>
          <div v-if="isVideoRecording" class="absolute top-2 left-2 flex items-center gap-2 bg-red-500 text-white px-3 py-1 rounded-full text-xs">
            <span class="w-2 h-2 bg-white rounded-full animate-pulse"></span>
            录制中
          </div>
        </div>
        <div class="analysis-section">
          <div class="analysis-summary grid grid-cols-2 gap-4 text-center p-3 bg-white/50 rounded-lg">
            <div><p class="text-xs text-gray-500">主要情绪</p><p class="text-lg font-bold text-blue-600">{{ getPrimaryEmotion(emotions) }}</p></div>
            <div><p class="text-xs text-gray-500">语音状态</p><p class="text-lg font-bold text-gray-700">{{ isRecording ? '采集中' : '待机' }}</p></div>
          </div>
        </div>
        <div class="emotion-bars-container space-y-2">
           <el-progress v-for="emotion in sortedEmotions" :key="emotion.name" :percentage="emotion.score" :stroke-width="8" striped striped-flow>
              <span class="text-xs text-gray-600">{{ emotion.name }}</span>
            </el-progress>
        </div>
      </aside>

      <main class="center-panel glass-card p-6 flex flex-col">
        <div class="question-display-area flex-grow flex flex-col gap-4">
          <div class="ai-presenter flex items-start gap-4">
            <el-avatar :src="aiAvatar" :size="48" class="flex-shrink-0 shadow-lg" />
            <div class="flex-grow">
              <div class="question-header flex items-center gap-4">
                <h2 class="font-bold text-xl text-gray-800">AI 面试官</h2>
                <el-tooltip :content="speechTooltip" placement="top" :disabled="!currentQuestion">
                  <el-button v-if="currentQuestion" @click="toggleSpeech" :icon="speechIcon" type="primary" circle />
                </el-tooltip>
              </div>
              <p class="question-progress text-xs text-gray-500 mt-1">问题 {{ currentQuestion?.sequence }} / {{ sessionInfo?.question_count }}</p>
            </div>
          </div>
          
          <div class="question-text-box bg-white/60 p-5 rounded-lg min-h-[150px] text-gray-900 text-lg leading-relaxed overflow-y-auto flex items-center">
            <p>{{ streamedQuestionText || currentQuestion?.question_text }}</p>
          </div>

          <div v-if="lastFeedback" class="feedback-box bg-green-100/80 p-3 rounded-lg text-sm text-green-800 border border-green-200">
            <strong>AI 简评 (上一问):</strong> {{ decodeURIComponent(lastFeedback) }}
          </div>
        </div>
        
        <div class="answer-input-area mt-6">
          <RichTextEditor v-model="userAnswer" placeholder="请在这里输入您的回答，或使用下方的语音输入功能..." />
          <div class="speech-control-bar flex items-center justify-center gap-4 p-3 mt-2 bg-white/50 rounded-lg">
            <el-tooltip content="开始语音输入" placement="top" :disabled="isListening">
              <el-button @click="startSpeech" :disabled="isListening" type="primary" circle :icon="Microphone" />
            </el-tooltip>
            <el-tooltip content="停止语音输入" placement="top" :disabled="!isListening">
              <el-button @click="stopSpeech" :disabled="!isListening" type="danger" circle :icon="SwitchButton" />
            </el-tooltip>
            <span v-if="isListening" class="text-sm text-red-500 animate-pulse">正在聆听...</span>
            <span v-else class="text-sm text-gray-500">点击麦克风开始语音回答</span>
          </div>
        </div>
      </main>

      <aside class="right-panel flex flex-col gap-6">
        <div class="controls glass-card p-4 flex flex-col items-center gap-4">
          <div class="panel-section-heading panel-section-heading--compact">
            <p class="panel-eyebrow">Interview Actions</p>
            <h3>操作面板</h3>
          </div>
          <div v-if="isUploading" class="w-full">
            <p class="text-xs text-gray-500 mb-2 text-center">正在上传录像...</p>
            <el-progress :percentage="uploadProgress" :stroke-width="6" />
          </div>
           <el-button type="primary" size="large" @click="submitAnswer" :loading="isSubmitting" :disabled="!userAnswer.trim()" class="w-full transition-all duration-300 hover:shadow-lg hover:-translate-y-1">
            {{ isSubmitting ? '处理中...' : '确认并进入下一题' }}
          </el-button>
          <el-tooltip
            :content="canFinish ? '点击结束本次面试并生成报告' : '至少回答一道题后才能结束面试'"
            placement="top"
            :disabled="isFinishing"
          >
            <el-button
              type="danger"
              @click="confirmFinishInterview"
              :loading="isFinishing"
              :disabled="!canFinish"
              class="w-full"
              plain
            >
              {{ isFinishing ? '正在结束...' : `结束面试 (${answeredCount}/${totalCount})` }}
            </el-button>
          </el-tooltip>
        </div>
        <div v-if="sessionInfo?.recording_enabled" class="recording-status glass-card p-4">
          <h3 class="uppercase text-xs font-semibold text-gray-400 tracking-wider mb-3">录像状态</h3>
          <div class="flex items-center gap-2">
            <el-icon :class="isVideoRecording ? 'text-red-500 animate-pulse' : 'text-gray-400'" :size="20">
              <VideoCamera />
            </el-icon>
            <span class="text-sm" :class="isVideoRecording ? 'text-red-500' : 'text-gray-500'">
              {{ isVideoRecording ? '正在录制面试视频' : '录像未启动' }}
            </span>
          </div>
        </div>
        <div class="tips glass-card p-4">
          <h3 class="uppercase text-xs font-semibold text-gray-400 tracking-wider mb-3">面试注意事项</h3>
          <ul class="text-xs text-gray-600 list-disc pl-4 space-y-2">
            <li>请确保网络通畅，选择光线充足、背景整洁的环境。</li>
            <li>请正视摄像头，保持声音清晰、语速适中。</li>
            <li>回答问题时，建议结合 STAR 法则，突出个人贡献和量化成果。</li>
          </ul>
        </div>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed, watch, shallowRef } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useFaceApi, emotionMap } from '@/composables/useFaceApi';
import { useTTS } from '@/composables/useTTS';
import { useSpeechRecognition } from '@/composables/useSpeechRecognition';
import { ElMessage, ElMessageBox, ElButton, ElProgress, ElIcon, ElAvatar, ElTooltip } from 'element-plus';
import { VideoPlay, VideoPause, RefreshRight, Microphone, SwitchButton, VideoCamera } from '@element-plus/icons-vue';
import { getInterviewSessionApi, submitAnswerStreamApi, finishInterviewApi, type InterviewSessionItem, type InterviewQuestionItem, type AnalysisFrame } from '@/api/modules/interview';
import { VideoUploader } from '@/api/modules/videoUpload';
import RichTextEditor from '@/components/common/RichTextEditor.vue';
import aiAvatar from '@/assets/images/image.png';

const route = useRoute();
const router = useRouter();
const sessionInfo = ref<InterviewSessionItem | null>(null);
const currentQuestion = ref<InterviewQuestionItem | null>(null);
const userAnswer = ref('');
const streamedQuestionText = ref('');
const lastFeedback = ref('');
const isSubmitting = ref(false);
const isFinishing = ref(false);
// Sprint 3: 流式追问的 abort 句柄，组件卸载时调用 abort() 取消
const streamAbortRef = ref<AbortController | null>(null);
const streamHandleRef = ref<{ cancel: () => void } | null>(null);
const { modelsLoaded, emotions, loadModels, detectFace, getPrimaryEmotion } = useFaceApi();
const { isSpeaking, isPaused, speak, pause, resume, cancel } = useTTS();
const videoRef = ref<HTMLVideoElement | null>(null);
const analysisInterval = ref<NodeJS.Timeout | null>(null);
let analysisFrames = ref<AnalysisFrame[]>([]);

const mediaRecorder = ref<MediaRecorder | null>(null);
const recordedChunks = ref<Blob[]>([]);
const isVideoRecording = ref(false);
const uploadProgress = ref(0);
const isUploading = ref(false);
const mediaStream = ref<MediaStream | null>(null);
const handleSpeechResult = (transcript: string) => {
  if (userAnswer.value.endsWith('</p>')) { userAnswer.value = userAnswer.value.slice(0, -4) + transcript + '</p>'; } 
  else { userAnswer.value += transcript; }
};
const { isListening, start: startSpeech, stop: stopSpeech } = useSpeechRecognition(handleSpeechResult);
const isRecording = computed(() => isListening.value);
const speechIcon = shallowRef(VideoPlay);
const speechTooltip = ref('播放问题');

watch([isSpeaking, isPaused], ([speaking, paused]) => {
  if (speaking && !paused) { speechIcon.value = VideoPause; speechTooltip.value = '暂停'; } 
  else if (speaking && paused) { speechIcon.value = VideoPlay; speechTooltip.value = '继续播放'; } 
  else { speechIcon.value = RefreshRight; speechTooltip.value = '重播问题'; }
}, { immediate: true });

const toggleSpeech = () => {
  const textToSpeak = streamedQuestionText.value || currentQuestion.value?.question_text;
  if (!textToSpeak) return;
  if (isSpeaking.value) {
    if (isPaused.value) { resume(); } else { pause(); }
  } else { speak(textToSpeak); }
};

// 已答题数（用于禁用"结束面试"按钮 + 提示）
const answeredCount = computed(() => {
  if (!sessionInfo.value?.questions) return 0;
  return sessionInfo.value.questions.filter(q => !!q.answer_text && q.answer_text.trim()).length;
});
const totalCount = computed(() => sessionInfo.value?.question_count ?? sessionInfo.value?.questions?.length ?? 0);
const canFinish = computed(() => answeredCount.value > 0 && !isFinishing.value);

// [核心修正 1/2] HTML 清洗函数 — Sprint 1 升级为 DOMPurify
// 旧的"遍历移除 style"是不够的：<a href="javascript:...">, <img onerror=...>, <iframe> 全部存活。
// 这里直接代理到统一工具。
import { sanitizeHtml as _sanitizeHtml } from '@/utils/sanitize';
const sanitizeHtml = (dirtyHtml: string): string => _sanitizeHtml(dirtyHtml);

const sortedEmotions = computed(() => {
  if (!emotions.value) return [];
  // 新版 useFaceApi 直接返回 Record<keyof emotionMap, number>
  return Object.entries(emotions.value)
    .map(([key, score]) => ({ name: emotionMap[key] || key, score: Math.round(score * 100) }))
    .sort((a, b) => b.score - a.score);
});

const setupCamera = async () => {
  if (import.meta.env.DEV) console.log('[dev] setupCamera 开始执行');
  if (import.meta.env.DEV) console.log('[dev] navigator.mediaDevices 可用?', !!navigator.mediaDevices);
  if (import.meta.env.DEV) console.log('[dev] secureContext?', window.isSecureContext);
  if (import.meta.env.DEV) console.log('[dev] 当前协议:', window.location.protocol);
  if (import.meta.env.DEV) console.log('[dev] videoRef 已挂载?', !!videoRef.value);

  if (!videoRef.value) {
    console.error('[诊断] videoRef 是 null，无法初始化摄像头');
    ElMessage.error('视频组件未挂载，请刷新页面重试');
    return;
  }

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    console.error('[诊断] 浏览器不支持 getUserMedia API');
    ElMessage.error('当前浏览器不支持摄像头/麦克风，请使用 Chrome / Edge 最新版');
    return;
  }

  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { width: 1280, height: 720 },
      audio: true
    });
    if (import.meta.env.DEV) console.log('[dev] getUserMedia 成功！轨道数:', stream.getTracks().length);
    mediaStream.value = stream;
    videoRef.value.srcObject = stream;
    videoRef.value.onloadedmetadata = () => {
      startAnalysis();
      if (import.meta.env.DEV) console.log('[dev][recording] sessionInfo.recording_enabled:', sessionInfo.value?.recording_enabled);
      if (sessionInfo.value?.recording_enabled) {
        if (import.meta.env.DEV) console.log('[dev][recording] 开始自动录制...');
        startVideoRecording();
      }
    };
  } catch (err: any) {
    console.error('[诊断] getUserMedia 失败 - 完整错误:', err);
    const name = err?.name || 'UnknownError';
    const message = err?.message || String(err);
    let hint = '';
    switch (name) {
      case 'NotAllowedError':
      case 'PermissionDeniedError':
        hint = '权限被拒绝。点击地址栏左侧的小锁图标 → 允许摄像头和麦克风 → 刷新页面。';
        break;
      case 'NotFoundError':
      case 'DevicesNotFoundError':
        hint = '未检测到摄像头或麦克风设备。请确认设备已连接且未被禁用。';
        break;
      case 'NotReadableError':
      case 'TrackStartError':
        hint = '设备被其他程序占用（如视频会议软件）。请关闭其他程序后刷新。';
        break;
      case 'OverconstrainedError':
        hint = '设备不支持请求的分辨率。请尝试降低画质。';
        break;
      case 'SecurityError':
        hint = '安全上下文错误。必须用 HTTPS 或 localhost 访问。';
        break;
      default:
        hint = `浏览器返回 ${name}: ${message}`;
    }
    ElMessage.error(`无法访问摄像头/麦克风：${hint}`, { duration: 8000 });
  }
};

const startVideoRecording = () => {
  if (!mediaStream.value) return;
  
  recordedChunks.value = [];
  const options = { mimeType: 'video/webm;codecs=vp9,opus' };
  
  try {
    mediaRecorder.value = new MediaRecorder(mediaStream.value, options);
  } catch (e) {
    try {
      mediaRecorder.value = new MediaRecorder(mediaStream.value, { mimeType: 'video/webm' });
    } catch (e2) {
      ElMessage.error("浏览器不支持视频录制");
      return;
    }
  }
  
  mediaRecorder.value.ondataavailable = (event) => {
    if (event.data.size > 0) {
      recordedChunks.value.push(event.data);
    }
  };
  
  mediaRecorder.value.start(1000);
  isVideoRecording.value = true;
  if (import.meta.env.DEV) console.log(`[dev][recording] 录制已启动`);
};

const stopVideoRecording = (): Promise<Blob | null> => {
  return new Promise((resolve) => {
    if (!mediaRecorder.value || !isVideoRecording.value) {
      resolve(null);
      return;
    }
    
    mediaRecorder.value.onstop = () => {
      const blob = new Blob(recordedChunks.value, { type: 'video/webm' });
      isVideoRecording.value = false;
      resolve(blob);
    };
    
    mediaRecorder.value.stop();
  });
};

const uploadVideo = async (videoBlob: Blob): Promise<string | null> => {
  isUploading.value = true;
  uploadProgress.value = 0;
  
  try {
    const uploader = new VideoUploader({
      onProgress: (progress) => {
        uploadProgress.value = progress;
      }
    });
    
    const taskId = await uploader.upload(videoBlob, `interview_${sessionInfo.value?.id}_${Date.now()}.webm`);
    return taskId;
  } catch (error) {
    ElMessage.error("视频上传失败");
    return null;
  } finally {
    isUploading.value = false;
  }
};
const startAnalysis = () => { if (analysisInterval.value) clearInterval(analysisInterval.value); analysisInterval.value = setInterval(async () => { if (videoRef.value) { await detectFace(videoRef.value); if (emotions.value) { const plainEmotions: Record<string, number> = {}; for (const key in emotionMap) { if (Object.prototype.hasOwnProperty.call(emotions.value, key)) { plainEmotions[key] = (emotions.value as any)[key]; } } analysisFrames.value.push({ timestamp: Date.now(), emotions: plainEmotions }); } } }, 1000); };
const fetchSessionData = async () => {
  try {
    const sessionId = route.params.id as string;
    const res = await getInterviewSessionApi(sessionId);
    sessionInfo.value = res;

    if (res.status === 'finished') {
      ElMessage.info("面试已完成，正在跳转到报告页面...");
      router.push({ name: 'ReportDetail', params: { id: sessionId } });
      return;
    }

    if (res.status === 'canceled') {
      ElMessage.warning("该面试已取消");
      router.push({ name: 'Dashboard' });
      return;
    }

    const unanswered = res.questions.filter(q => !q.answer_text);
    if (unanswered.length > 0) {
      currentQuestion.value = unanswered[0];
      streamedQuestionText.value = '';
      return;
    }

    currentQuestion.value = res.questions[res.questions.length - 1] || null;
  } catch (error) {
    ElMessage.error("加载面试信息失败");
  }
};

const submitAnswer = async () => {
  cancel();
  stopSpeech();
  if (!sessionInfo.value || !currentQuestion.value || !userAnswer.value.trim()) return;
  isSubmitting.value = true;
  streamedQuestionText.value = '';

  // [核心修正 2/2] 在提交前清洗 HTML
  const cleanAnswer = sanitizeHtml(userAnswer.value);

  // Sprint 3: 使用 AbortController，组件卸载时自动取消流式请求
  streamAbortRef.value = new AbortController();
  try {
    const handle = submitAnswerStreamApi(sessionInfo.value.id, {
        question_id: currentQuestion.value.id,
        answer_text: cleanAnswer, // 使用清洗后的数据
        analysis_data: analysisFrames.value,
      }, (chunk) => { streamedQuestionText.value += chunk; }, streamAbortRef.value.signal);
    streamHandleRef.value = handle;
    const result = await handle.promise;
    lastFeedback.value = result.feedback;
    if (result.isFinished) {
      confirmFinishInterview(true);
    } else {
      await fetchSessionData();
      userAnswer.value = '';
      analysisFrames.value = [];
    }
  } catch (error) {
    if ((error as any)?.name === 'AbortError') {
      // 用户主动离开页面，正常情况
      return;
    }
    ElMessage.error("提交失败，请重试。");
  } finally {
    isSubmitting.value = false;
    streamHandleRef.value = null;
    streamAbortRef.value = null;
  }
};
const confirmFinishInterview = async (isAutoFinish: boolean | Event = false) => {
  if (import.meta.env.DEV) console.log(`[dev][end] 按钮被点击, isAutoFinish=`, isAutoFinish, 'sessionInfo=', !!sessionInfo.value);
  cancel();
  stopSpeech();

  // 判断面试信息是否完整（未答完所有题目视为不完整）
  const isIncomplete =
    !!sessionInfo.value &&
    (answeredCount.value === 0 || answeredCount.value < totalCount.value);

  // 面试信息不完整：跳过报告生成，直接弹窗询问是否返回仪表盘
  if (isIncomplete) {
    if (import.meta.env.DEV) console.log('[dev][end] 面试信息不完整，走"返回仪表盘"分支');
    try {
      await ElMessageBox.confirm(
        `您仅回答了 ${answeredCount.value}/${totalCount.value} 道题，面试信息不完整，将不会生成报告。是否返回仪表盘？`,
        '面试信息不完整',
        {
          confirmButtonText: '返回仪表盘',
          cancelButtonText: '继续面试',
          type: 'warning',
          closeOnClickModal: false,
        }
      );
      if (import.meta.env.DEV) console.log(`[dev][end] 用户选择返回仪表盘`);
      ElMessage.warning('面试信息不完整，未生成报告');
      // 停止录像但不上传，避免无谓开销
      if (isVideoRecording.value) {
        await stopVideoRecording();
      }
      await router.push({ name: 'Dashboard' });
    } catch {
      if (import.meta.env.DEV) console.log(`[dev][end] 用户选择继续面试`);
      ElMessage.info('面试已继续');
    }
    return;
  }

  const action = async () => {
    if (import.meta.env.DEV) console.log('[dev][end] 用户点击了"确定"');
    isFinishing.value = true;
    if (!sessionInfo.value) {
      // 【核心修复】之前这里直接 return，没任何反馈，用户以为按钮死了
      ElMessage.error('面试信息尚未加载完成，请稍后再试或刷新页面');
      isFinishing.value = false;
      return;
    }

    if (import.meta.env.DEV) console.log('[dev][rec] 结束面试 - recording_enabled:', sessionInfo.value.recording_enabled, 'isVideoRecording:', isVideoRecording.value);

    let videoUploadId: string | null = null;

    if (isVideoRecording.value) {
      if (import.meta.env.DEV) console.log(`[dev][recording] 正在停止录制...`);
      const videoBlob = await stopVideoRecording();
      if (import.meta.env.DEV) console.log(`[dev][recording] 录制停止，blob大小:`, videoBlob?.size);
      if (videoBlob && videoBlob.size > 0) {
        ElMessage.info("正在上传面试录像，请稍候...");
        videoUploadId = await uploadVideo(videoBlob);
        if (videoUploadId) {
          ElMessage.success("录像上传成功");
          if (import.meta.env.DEV) console.log(`[dev][recording] 上传成功，taskId:`, videoUploadId);
        }
      } else {
        if (import.meta.env.DEV) console.log(`[dev][recording] 录制数据为空或不存在`);
      }
    } else {
      if (import.meta.env.DEV) console.log(`[dev][recording] 当前没有在录制`);
    }

    try {
      if (import.meta.env.DEV) console.log(`[dev][end] 调用 finishInterviewApi, sessionId=`, sessionInfo.value.id);
      const report = await finishInterviewApi(sessionInfo.value.id, {
        video_upload_id: videoUploadId || undefined
      });
      if (import.meta.env.DEV) console.log(`[dev][end] 后端返回:`, report);
      if (report?.error) {
        throw new Error(report.error);
      }
      ElMessage.success("面试结束，正在生成报告...");
      await router.push({ name: 'ReportDetail', params: { id: sessionInfo.value.id } });
      if (import.meta.env.DEV) console.log(`[dev][end] 已跳转到 ReportDetail`);
    } catch (error: any) {
      console.error('[结束面试] 出错:', error);
      const status = error?.response?.status;
      const backendMsg = error?.response?.data?.detail || error?.response?.data?.error;
      let message: string;
      if (status === 400 && answeredCount.value === 0) {
        message = '还没有任何有效回答，至少回答一道题后才能结束面试';
      } else if (status === 400) {
        message = `后端校验失败：${backendMsg || '请确认至少有一道有效回答'}`;
      } else {
        message = backendMsg || error?.message || "结束面试失败";
      }
      ElMessage.error(message);
    } finally {
      isFinishing.value = false;
    }
  };

  // 自动结束（来自 submitAnswer 流式响应）直接执行
  if (isAutoFinish === true) {
    if (import.meta.env.DEV) console.log('[dev][end] 自动结束路径，跳过确认弹窗');
    return action();
  }

  // 手动结束：显示确认弹窗
  if (import.meta.env.DEV) console.log(`[dev][end] 显示确认弹窗`);
  try {
    await ElMessageBox.confirm('您确定要提前结束本次面试吗？', '确认结束', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning',
      closeOnClickModal: false,
    });
    if (import.meta.env.DEV) console.log('[dev][end] 用户点了"确定"');
    await action();
  } catch {
    // 用户点了取消
    if (import.meta.env.DEV) console.log('[dev][end] 用户点了"取消"');
    ElMessage.info('面试已继续');
  }
};
onMounted(async () => {
  if (import.meta.env.DEV) console.log('[dev] InterviewRoom onMounted 开始');
  if (import.meta.env.DEV) console.log('[dev] 环境摘要:', {
    userAgent: navigator.userAgent,
    isSecureContext: window.isSecureContext,
    hasMediaDevices: !!navigator.mediaDevices,
    hasSpeechRecognition: !!(window.SpeechRecognition || (window as any).webkitSpeechRecognition),
    hasSpeechSynthesis: 'speechSynthesis' in window,
    faceApiLoaded: modelsLoaded.value,
  });
  if (import.meta.env.DEV) console.log('[dev] Step 1/3: 加载 face-api 模型...');
  await loadModels();
  if (import.meta.env.DEV) console.log('[dev] Step 2/3: 拉取 session 数据...');
  await fetchSessionData();
  if (import.meta.env.DEV) console.log('[dev] Step 3/3: 初始化摄像头...');
  await setupCamera();
  if (import.meta.env.DEV) console.log('[dev] onMounted 全部完成');
});
onUnmounted(() => {
  // Sprint 3: 取消进行中的流式追问，避免组件卸载后回调继续 setState
  if (streamAbortRef.value) streamAbortRef.value.abort();
  if (streamHandleRef.value) streamHandleRef.value.cancel();

  if (analysisInterval.value) clearInterval(analysisInterval.value);
  if (mediaRecorder.value && isVideoRecording.value) {
    mediaRecorder.value.stop();
  }
  // Sprint 3: 释放 MediaStream（之前漏了 mic 轨道）
  if (mediaStream.value) {
    mediaStream.value.getTracks().forEach(track => track.stop());
    mediaStream.value = null;
  }
  if (videoRef.value && videoRef.value.srcObject) {
    (videoRef.value.srcObject as MediaStream).getTracks().forEach(track => track.stop());
    videoRef.value.srcObject = null;
  }
  cancel();
  stopSpeech();
});
</script>

<style scoped>
.glass-card {
  background: rgba(255, 255, 255, 0.58);
  backdrop-filter: blur(18px) saturate(180%);
  -webkit-backdrop-filter: blur(18px) saturate(180%);
  border: 1px solid rgba(220, 232, 250, 0.82);
  border-radius: 28px;
  box-shadow: 0 24px 55px rgba(35, 63, 110, 0.12);
}

.interview-room-container {
  overflow: hidden;
  background:
    radial-gradient(circle at top left, rgba(96, 155, 255, 0.12), transparent 25%),
    radial-gradient(circle at top right, rgba(67, 207, 164, 0.08), transparent 20%),
    linear-gradient(180deg, #f6f9ff 0%, #eff4fb 100%);
}

.main-content-grid {
  display: grid;
  grid-template-columns: 320px 1fr 290px;
  grid-template-rows: calc(100vh - 6rem);
  gap: 1.5rem;
}

.panel-section-heading {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.panel-section-heading--compact {
  width: 100%;
}

.panel-eyebrow {
  margin: 0;
  color: #6d86b2;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
}

.panel-section-heading h3 {
  margin: 0;
  color: #1c2e4d;
  font-size: 22px;
}

.left-panel,
.center-panel,
.right-panel .glass-card {
  position: relative;
}

.video-container {
  border-radius: 24px;
  border: 1px solid rgba(222, 232, 246, 0.9);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.8);
}

.analysis-summary {
  border: 1px solid rgba(223, 232, 245, 0.9);
  border-radius: 20px;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.92) 0%, rgba(245, 248, 255, 0.82) 100%) !important;
}

.emotion-bars-container {
  padding: 16px 18px;
  border: 1px solid rgba(223, 232, 245, 0.95);
  border-radius: 22px;
  background: rgba(255, 255, 255, 0.72);
}

.center-panel {
  padding: 28px !important;
}

.question-display-area {
  gap: 20px !important;
}

.ai-presenter {
  padding: 18px 20px;
  border: 1px solid rgba(222, 231, 245, 0.92);
  border-radius: 24px;
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.9) 0%, rgba(239, 245, 255, 0.72) 100%);
}

.question-header h2 {
  color: #172944 !important;
  font-size: 22px;
}

.question-progress {
  color: #70819b !important;
  font-size: 13px !important;
}

.question-text-box {
  min-height: 220px !important;
  padding: 28px !important;
  border: 1px solid rgba(225, 233, 245, 0.95);
  border-radius: 28px !important;
  background: linear-gradient(180deg, rgba(255, 255, 255, 0.93) 0%, rgba(247, 250, 255, 0.88) 100%) !important;
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.85);
}

.question-text-box p {
  margin: 0;
  color: #1f2f4c;
  font-size: 28px;
  line-height: 1.7;
}

.feedback-box {
  border-radius: 20px !important;
  box-shadow: 0 14px 28px rgba(76, 148, 91, 0.08);
}

.answer-input-area {
  margin-top: 22px !important;
  padding-top: 22px;
  border-top: 1px solid rgba(223, 231, 244, 0.9);
}

.speech-control-bar {
  border: 1px solid rgba(222, 231, 245, 0.9);
  border-radius: 20px !important;
  background: rgba(255, 255, 255, 0.78) !important;
}

.controls {
  gap: 16px !important;
}

.controls :deep(.el-button--primary) {
  min-height: 52px;
  border: none;
  border-radius: 16px;
  background: linear-gradient(135deg, #2a65d8 0%, #5f9fff 100%);
  box-shadow: 0 18px 28px rgba(42, 101, 216, 0.18);
}

.controls :deep(.el-button--danger.is-plain) {
  min-height: 48px;
  border-radius: 16px;
}

.recording-status,
.tips {
  border-radius: 24px;
}

.tips ul {
  line-height: 1.8;
}

:deep(.el-progress-bar__outer) {
  background: #e9eff8;
}

:deep(.el-progress-bar__inner) {
  border-radius: 999px;
}

@media (max-width: 1280px) {
  .main-content-grid {
    grid-template-columns: 300px 1fr;
    grid-template-rows: auto;
  }

  .right-panel {
    grid-column: 1 / -1;
    flex-direction: row;
    align-items: flex-start;
  }

  .right-panel .controls,
  .right-panel .tips,
  .right-panel .recording-status {
    flex: 1;
  }
}

@media (max-width: 768px) {
  .interview-room-container {
    overflow-y: auto;
    padding: 16px;
  }

  .main-content-grid {
    display: flex;
    flex-direction: column;
    height: auto;
  }

  .right-panel {
    flex-direction: column;
  }

  .question-text-box p {
    font-size: 22px;
  }
}
</style>
