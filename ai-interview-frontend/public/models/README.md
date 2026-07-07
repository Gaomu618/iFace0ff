# public/models/ —— 前端 AI 模型权重

> 升级时间：2026-06
> 用途：浏览器端人脸检测 + 7 类情绪识别

## 当前需要的文件

| 文件 | 大小 | 来源 | 用途 |
|---|---|---|---|
| `face_landmarker.task` | ~5 MB | MediaPipe 官方 | 人脸检测 + 468 关键点 |
| `hsemotion.onnx` | ~17 MB | HuggingFace `pyAgh/HSEmotion-ONNX` | 7 类情绪分类 |
| `wasm/vision_wasm_internal.js` 等 | ~3 MB | `@mediapipe/tasks-vision` 包内 | MediaPipe WASM 运行时 |

## 一键拉取脚本（在 `ai-interview-frontend/` 根目录执行）

Windows PowerShell：

```powershell
# 1) MediaPipe FaceLandmarker 模型
Invoke-WebRequest -Uri "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task" -OutFile "public/models/face_landmarker.task"

# 2) HSEmotion ONNX 模型（如果 pyAgh/HSEmotion-ONNX 仓库不可用，备选：lukfor/HSEmotion-ONNX）
Invoke-WebRequest -Uri "https://huggingface.co/pyAgh/HSEmotion-ONNX/resolve/main/hsemotion.onnx" -OutFile "public/models/hsemotion.onnx"

# 3) MediaPipe WASM 运行时（从 node_modules 复制）
Copy-Item -Path "node_modules/@mediapipe/tasks-vision/wasm/*" -Destination "public/models/wasm/" -Recurse -Force
```

Linux/macOS / Git Bash：

```bash
curl -L -o public/models/face_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task

curl -L -o public/models/hsemotion.onnx \
  https://huggingface.co/pyAgh/HSEmotion-ONNX/resolve/main/hsemotion.onnx

mkdir -p public/models/wasm
cp -r node_modules/@mediapipe/tasks-vision/wasm/* public/models/wasm/
```

## 历史文件清理（face-api.js 2026-06 升级后已不再使用）

以下文件可安全删除（约 18 MB）：

- `tiny_face_detector_model-shard1`
- `tiny_face_detector_model-weights_manifest.json`
- `face_landmark_68_model-shard1`
- `face_landmark_68_model-weights_manifest.json`
- `face_expression_model-shard1`
- `face_expression_model-weights_manifest.json`
- `face_landmark_68_tiny_model-shard1` + manifest
- `mtcnn_model-shard1` + manifest
- `ssd_mobilenetv1_model-shard1` + `ssd_mobilenetv1_model-shard2` + manifest
- `face_recognition_model-shard1` + `shard2` + manifest
- `age_gender_model-shard1` + manifest

清理脚本（PowerShell）：

```powershell
Remove-Item public/models/tiny_face_detector_model* -Force
Remove-Item public/models/face_landmark_68_model* -Force
Remove-Item public/models/face_expression_model* -Force
Remove-Item public/models/face_landmark_68_tiny_model* -Force
Remove-Item public/models/mtcnn_model* -Force
Remove-Item public/models/ssd_mobilenetv1_model* -Force
Remove-Item public/models/face_recognition_model* -Force
Remove-Item public/models/age_gender_model* -Force
```

## 注意事项

1. **HSEmotion 输出顺序**：`[angry, disgusted, fearful, happy, sad, surprised, neutral]`。
   如果下载到的 ONNX 模型类别顺序不同，需要调整 `useFaceApi.ts` 里的 `EMOTION_KEYS` 常量。
2. **HSEmotion 输入预处理**：mean=0.5, std=0.5，归一化到 [-1, 1]，RGB 通道，224×224。
3. **MediaPipe 模型下载失败**会触发 `ElMessage.error('加载面部识别模型失败。')`，UI 仍可继续但情绪面板永远显示"未检测到"。
4. **首屏白屏**：MediaPipe WASM + ONNX 加载总计 ~25 MB，建议在 `InterviewRoom.vue` onMounted 阶段才加载，不要在路由 guard 里。