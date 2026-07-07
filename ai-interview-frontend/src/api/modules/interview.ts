// src/api/modules/interview.ts
import { useAuthStore } from '@/store/modules/auth';
import request from '@/api/request';
import { getInterviewReportApi as getReportApi } from './report';

// --- 类型定义 ---
export interface UserInfo { id: number; username: string; email: string; }

export interface AnalysisFrame { timestamp: number; emotions: Record<string, number>; action?: string; }

export interface InterviewQuestionItem { id: number; question_text: string; sequence: number; answer_text: string; ai_feedback?: { feedback?: string }; analysis_data?: AnalysisFrame[]; }
export interface InterviewSessionItem { id: string; user: UserInfo; job_position: string; status: string; question_count: number; questions: InterviewQuestionItem[]; started_at: string; recording_enabled?: boolean; video_upload_task?: string; }
export interface StartInterviewData { job_position: string; resume_id?: number; question_count?: number; recording_enabled?: boolean; }
export interface SubmitAnswerData { question_id: number; answer_text: string; analysis_data?: AnalysisFrame[]; video_data?: string; video_upload_id?: string; }
export interface SubmitAnswerResponse { feedback: string; next_question?: InterviewQuestionItem; interview_finished?: boolean; }
export interface UnfinishedCheckResponse { has_unfinished: boolean; session_id?: string; job_position?: string; }

export interface RecordingStatusResponse {
  has_recording: boolean;
  video_url: string | null;
  status: 'pending' | 'uploading' | 'transcoding' | 'completed' | 'failed' | null;
  progress: number;
  error_message: string | null;
}

export interface FinishInterviewData {
  video_data?: string;
  video_upload_id?: string;
}

export interface FinishInterviewResponse {
  message: string;
  report_id: string;
}

export interface AIReferenceAnswerResponse {
  answer: string;
}

// --- 非流式 API ---
export const getInterviewSessionApi = (sessionId: string): Promise<InterviewSessionItem> => { return request({ url: `/interviews/${sessionId}/`, method: 'get' }); };
export const checkUnfinishedInterviewApi = (): Promise<UnfinishedCheckResponse> => { return request({ url: '/interviews/check-unfinished/', method: 'get' }); };
export const abandonUnfinishedInterviewApi = (sessionId: number | string): Promise<{ message: string; abandoned: boolean; session_id?: number }> => { return request({ url: `/interviews/${sessionId}/cancel/`, method: 'post' }); };
export const startInterviewApi = (data: StartInterviewData, force: boolean = false): Promise<InterviewSessionItem> => {
  return request({ url: `/interviews/start/?force=${force}`, method: 'post', data });
};
export const getInterviewReportApi = getReportApi;

export const getRecordingStatusApi = (sessionId: string): Promise<RecordingStatusResponse> => {
  return request({
    url: `/interviews/${sessionId}/recording/`,
    method: 'get',
  });
};

export const finishInterviewApi = (sessionId: string, data?: FinishInterviewData): Promise<FinishInterviewResponse> => {
  return request({
    url: `/interviews/${sessionId}/finish/`,
    method: 'post',
    data: data || {},
  });
};

export const getAIReferenceAnswerApi = (questionId: number): Promise<AIReferenceAnswerResponse> => {
  return request({
    url: `/interviews/questions/${questionId}/reference-answer/`,
    method: 'get',
  });
};

// --- 流式 API（Sprint 3: AbortController 支持） ---

export interface SubmitAnswerStreamHandle {
  promise: Promise<{ feedback: string; isFinished: boolean; }>;
  cancel: () => void;
}

export const submitAnswerStreamApi = (
  sessionId: string,
  data: SubmitAnswerData,
  onDelta: (chunk: string) => void,
  externalSignal?: AbortSignal
): SubmitAnswerStreamHandle => {
  const controller = new AbortController();
  // 如果外部传入了 signal，把它接进来；外部 abort 时我们也跟着 abort
  if (externalSignal) {
    if (externalSignal.aborted) controller.abort();
    else externalSignal.addEventListener('abort', () => controller.abort(), { once: true });
  }

  const promise = (async () => {
    const baseUrl = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/api\/v1\/?$/, '');
    const finalUrl = `${baseUrl}/api/v1/interviews/${sessionId}/submit-answer-stream/`;

    // 走原生 fetch，因为 axios 流式体验较差；携带 cookie 即可鉴权（Sprint 1）
    const response = await fetch(finalUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify(data),
      signal: controller.signal,
    });

    if (!response.ok) {
      throw new Error(`服务器响应错误: ${response.status}`);
    }

    if (response.headers.get('Content-Type')?.includes('application/json')) {
      const result = await response.json();
      if (result.interview_finished) {
        return { feedback: result.feedback || '', isFinished: true };
      }
    }

    if (!response.body) {
      throw new Error('响应体为空');
    }

    const feedback = response.headers.get('X-Feedback') || '';
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = decoder.decode(value, { stream: true });
        onDelta(chunk);
      }
    } catch (e) {
      // AbortError 时让上游感知
      if ((e as any)?.name === 'AbortError') {
        try { reader.releaseLock(); } catch { /* ignore */ }
        throw e;
      }
      throw e;
    }

    return { feedback, isFinished: false };
  })();

  return {
    promise,
    cancel: () => controller.abort(),
  };
};