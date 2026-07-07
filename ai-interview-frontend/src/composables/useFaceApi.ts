/**
 * useFaceApi —— 2026-06 全栈升级
 *
 * 混合管线（环境适配版）：
 *   - 人脸检测：MediaPipe Tasks Vision `FaceLandmarker`
 *     （比旧 face-api.js 的 tinyFaceDetector 更鲁棒，468 关键点）
 *   - 情绪分类：@vladmandic/face-api 的 `FaceExpressionNet`
 *     （face-api.js 的现代维护 fork；复用项目里已下载的
 *      face_expression_model-shard1，无需下载新模型）
 *
 * 对外契约（与原 face-api.js 版本完全一致）：
 *   - `emotions.value` 仍是 `Record<string, number> | null`
 *   - 键为 7 类英文名（neutral/happy/sad/angry/fearful/disgusted/surprised）
 *   - `getPrimaryEmotion(expressions)` 返回中文标签
 *   - `modelsLoaded` / `error` / `loadModels` / `detectFace` 行为不变
 *
 * 文件清单（public/models/）：
 *   - face_landmarker.task        ~3.6 MB  MediaPipe 检测模型（已下载）
 *   - wasm/*.js + *.wasm          ~33 MB   MediaPipe 运行时（已从 node_modules 拷贝）
 *   - face_expression_model-shard1 + manifest  ~330 KB 情绪模型（旧 face-api.js 资源复用）
 */
import { ref } from 'vue';
import { FilesetResolver, FaceLandmarker, type FaceLandmarkerResult } from '@mediapipe/tasks-vision';
import * as faceapi from '@vladmandic/face-api';
import { ElMessage } from 'element-plus';

export const emotionMap: Record<string, string> = {
  neutral: '平静',
  happy: '开心',
  sad: '悲伤',
  angry: '生气',
  fearful: '害怕',
  disgusted: '厌恶',
  surprised: '惊讶',
};

export type FaceExpressions = Record<keyof typeof emotionMap, number>;

export function useFaceApi() {
  const modelsLoaded = ref(false);
  const emotions = ref<FaceExpressions | null>(null);
  const error = ref<string | null>(null);

  // MediaPipe FaceLandmarker（人脸检测）
  let landmarker: FaceLandmarker | null = null;
  // face-api.js emotion net
  let expressionNet: faceapi.FaceExpressionNet | null = null;
  // 离屏画布：把裁好的脸 resize 成 48x48 灰度，喂给 face-api.js
  const faceCanvas = document.createElement('canvas');
  faceCanvas.width = 48;
  faceCanvas.height = 48;
  const faceCtx = faceCanvas.getContext('2d', { willReadFrequently: true });

  /**
   * 从 MediaPipe 给出的 468 个关键点中算出包围盒，裁脸到离屏 canvas。
   * MediaPipe 的归一化坐标 (x, y) ∈ [0, 1] 相对视频元素本身。
   */
  const cropFaceToCanvas = (
    video: HTMLVideoElement,
    landmarks: { x: number; y: number }[],
  ): { sx: number; sy: number; sw: number; sh: number } | null => {
    if (!faceCtx) return null;
    let minX = 1, minY = 1, maxX = 0, maxY = 0;
    for (const p of landmarks) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    }
    // 关键点只覆盖面部主体；外扩 20% 把下巴/额头包进来
    const padX = (maxX - minX) * 0.2;
    const padY = (maxY - minY) * 0.2;
    minX = Math.max(0, minX - padX);
    minY = Math.max(0, minY - padY);
    maxX = Math.min(1, maxX + padX);
    maxY = Math.min(1, maxY + padY);
    const sx = Math.round(minX * video.videoWidth);
    const sy = Math.round(minY * video.videoHeight);
    const sw = Math.max(1, Math.round((maxX - minX) * video.videoWidth));
    const sh = Math.max(1, Math.round((maxY - minY) * video.videoHeight));
    return { sx, sy, sw, sh };
  };

  const loadModels = async () => {
    try {
      if (import.meta.env.DEV) console.log('[FaceApi] 开始加载 MediaPipe + face-api 情绪模型...');

      // 1) MediaPipe FaceLandmarker
      const vision = await FilesetResolver.forVisionTasks('/models/wasm');
      landmarker = await FaceLandmarker.createFromOptions(vision, {
        baseOptions: {
          modelAssetPath: '/models/face_landmarker.task',
          delegate: 'GPU',
        },
        runningMode: 'VIDEO',
        numFaces: 1,
        outputFaceBlendshapes: false,
        outputFacialTransformationMatrixes: false,
      });

      // 2) face-api.js 情绪模型（复用项目原有资源）
      await faceapi.nets.faceExpressionNet.loadFromUri('/models');
      expressionNet = faceapi.nets.faceExpressionNet;

      modelsLoaded.value = true;
      if (import.meta.env.DEV) console.log('[FaceApi] 模型加载成功:', {
        mediapipe: !!landmarker,
        emotionNet: !!expressionNet,
      });
    } catch (e) {
      error.value = '加载面部识别模型失败。';
      console.error('[FaceApi]', error.value, e);
      ElMessage.error(error.value);
    }
  };

  const detectFace = async (videoElement: HTMLVideoElement): Promise<void> => {
    if (!modelsLoaded.value || !landmarker || !expressionNet || !faceCtx || !videoElement) {
      return;
    }
    try {
      // 1) MediaPipe 检测 → landmarks
      const ts = performance.now();
      const result: FaceLandmarkerResult = landmarker.detectForVideo(videoElement, ts);
      const first = result.faceLandmarks?.[0];
      if (!first || first.length === 0) {
        emotions.value = null;
        return;
      }

      // 2) 裁脸到 48x48 灰度 canvas（face-api.js emotion net 输入尺寸）
      const box = cropFaceToCanvas(videoElement, first);
      if (!box) {
        emotions.value = null;
        return;
      }
      faceCtx.fillStyle = '#000';
      faceCtx.fillRect(0, 0, 48, 48);
      faceCtx.drawImage(videoElement, box.sx, box.sy, box.sw, box.sh, 0, 0, 48, 48);

      // 3) 把 canvas 转 tf.Tensor3D → 扩展为 tf.Tensor4D（face-api.js 期望 batch 维度）
      const tf = (faceapi as any).tf;
      if (!tf) {
        emotions.value = null;
        return;
      }
      const tensor3d = tf.browser.fromPixels(faceCanvas, 1); // 1 = grayscale
      const tensor4d = tensor3d.expandDims(0) as any;

      // 4) 推理 → FaceExpressions
      const out = expressionNet.forwardInput(tensor4d);
      // out 是 shape [1, 7] 的 Tensor2D
      const data = await out.data();
      // 关键：face-api.js 的输出顺序 = [neutral, happy, sad, angry, fearful, disgusted, surprised]
      const keys: (keyof typeof emotionMap)[] = [
        'neutral', 'happy', 'sad', 'angry', 'fearful', 'disgusted', 'surprised',
      ];
      const record = {} as FaceExpressions;
      keys.forEach((k, i) => { record[k] = data[i] ?? 0; });

      // 清理
      tensor3d.dispose();
      tensor4d.dispose();
      out.dispose();
      emotions.value = record;
    } catch (e) {
      console.error('[FaceApi] detectFace 出错:', e);
      emotions.value = null;
    }
  };

  const getPrimaryEmotion = (expressions: FaceExpressions | null): string => {
    if (!expressions) return '未检测到';
    let topKey: keyof typeof emotionMap | null = null;
    let topVal = -Infinity;
    for (const k of Object.keys(emotionMap) as (keyof typeof emotionMap)[]) {
      const v = expressions[k] ?? 0;
      if (v > topVal) { topVal = v; topKey = k; }
    }
    return topKey ? (emotionMap[topKey] || '未知') : '未检测到';
  };

  return {
    modelsLoaded,
    emotions,
    error,
    loadModels,
    detectFace,
    getPrimaryEmotion,
  };
}