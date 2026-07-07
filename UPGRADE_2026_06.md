# 2026-06 全栈 AI 升级 — 部署状态

> 本文档既记录**升级方案**，也记录**已部署完成的状态**（截至 2026-06-25）。
> 升级范围：LLM 默认模型（MiniMax-Text-01 → MiniMax-M3）+ AIModel `is_default` 字段 + 5 个 LLM 调用点切到 json_schema 严格模式 + face-api.js → MediaPipe + face-api 混合管线 + 博客推荐从 tag 匹配 → ChromaDB 向量检索。

---

## ✅ 已完成（2026-06-25 实测）

### 后端
| 步骤 | 状态 | 备注 |
|---|---|---|
| `pip install chromadb fastembed jieba scikit-learn` | ✅ | Python 3.14.0；Chromadb 1.5.9、fastembed 0.8.0、jieba 0.42.1、sklearn 1.9.0 |
| `python manage.py migrate` | ✅ | `system.0005_aimodel_is_default` 已应用 |
| AIModel 加 `MiniMax-M3` + `is_default=True` | ✅ | id=2，老 `MiniMax-Text-01` 自动取消默认 |
| Chroma 服务 | ✅ | `chroma.exe run --path ./.chroma_data --port 8001`（PID 持续运行） |
| RAG 嵌入策略 | ✅ | **sklearn TF-IDF + jieba**（fastembed 0.8.0 不内置中文 ONNX 模型，环境 SSL 又卡 HuggingFace 下载，所以走 TF-IDF） |
| RAG 端到端测试 | ✅ | 创建/embedding/推荐/删除全链路通；Chroma 实际条数正常 |
| Celery worker | ✅ | Redis broker OK，`blog.tasks.embed_post_task` 已注册并通过实测 |

### 前端
| 步骤 | 状态 | 备注 |
|---|---|---|
| `face_landmarker.task` (3.6 MB) | ✅ | MediaPipe 官方 Google CDN |
| MediaPipe WASM (33 MB) | ✅ | 从 `node_modules/@mediapipe/tasks-vision/wasm/` 拷贝到 `public/models/wasm/` |
| `@mediapipe/tasks-vision` 0.10.35 | ✅ | 人脸检测 |
| `@vladmandic/face-api` 1.7.15 | ✅ | 情绪分类（face-api.js 的现代维护 fork） |
| `onnxruntime-web` | ❌ 移除 | 改用 `@vladmandic/face-api` 后不需要 |
| `face_expression_model-shard1` + manifest | ✅ 复用 | 项目原有资源，无需下载新模型 |
| `npm run build` | ✅ | 38.94s，InterviewRoom chunk 1.4MB（含 MediaPipe + TF.js） |

---

## 🚀 你现在能用的

### 1. Django dev server（已经在跑）
```bash
cd ai_interview_backend
python manage.py runserver
```
默认 `http://127.0.0.1:8000`。

### 2. Chroma 向量库（已经在跑）
```bash
# 后台运行中，task id: bi2hpmets
# 心跳验证：
curl http://localhost:8001/api/v2/heartbeat
# {"nanosecond heartbeat":...}
```

### 3. Celery worker（已经在跑）
```bash
# 后台运行中，task id: bkhj9heh3
# 9 个 task 已注册，含 blog.tasks.embed_post_task
```

### 4. 前端 dev server
```bash
cd ai-interview-frontend
npm run dev
# 默认 http://localhost:5173
```
打开浏览器进入 `/interview-room/<id>`，摄像头 + MediaPipe 检测 + 7 类情绪应该都能工作。

---

## 🔧 环境差异（与原始升级方案的偏差）

| 项 | 计划 | 实际 | 原因 |
|---|---|---|---|
| Embedding 模型 | `BAAI/bge-small-zh-v1.5` via fastembed | sklearn TF-IDF + jieba | fastembed 0.8.0 内置只有 `BAAI/bge-base-en-v1.5`（英文）；HuggingFace 上的中文 ONNX 仓库要么 401（私有）要么 404。SSL 还卡 revocation check，无法下载。TF-IDF 在 ~1000 篇博客量级的中文文本召回质量足够，未来要换真 embedding 把 `blog/rag.py` 的 `_embed_text()` 改回去即可 |
| Chroma 端口 | 8000 | 8001 | 8000 被 Django 占着 |
| Chroma 部署 | Docker `chroma/chroma` | `chroma.exe run` 进程模式 | Docker Desktop API 返回 500（v1.54/v1.55 握手失败） |
| Celery pool | `-P gevent` | `-P threads --concurrency=2` | gevent 没装；threads 池够用 |
| 情绪模型 | ONNX HSEmotion | `@vladmandic/face-api` 的 expression net（48×48 灰度 → 7 类） | HuggingFace 上 5 个候选 URL 全 401/404；改用 face-api.js 现代 fork + 项目原有 `face_expression_model-shard1`，零下载 |
| 检测模型 | MediaPipe FaceLandmarker | 同左 | 唯一成功下载（Google CDN OK） |

---

## 📁 关键文件改动清单

### 后端
| 路径 | 改动 |
|---|---|
| `interviews/ai_services.py` | 默认 `MiniMax-M3`、json_schema 严格模式、13 处 `print` 改 logger |
| `system/models.py` + `system/migrations/0005_aimodel_is_default.py` | `AIModel.is_default` 字段 |
| `system/admin.py` | admin 列表加 `is_default` 编辑 |
| `blog/rag.py` | **新文件** — sklearn TF-IDF + Chroma 客户端 |
| `blog/signals.py` | `post_save` → `embed_post_task.delay`，`post_delete` → 清理 Chroma |
| `blog/tasks.py` | `embed_post_task` 带 autoretry |
| `blog/views.py` | 推荐切到 `rag.recommend_posts` |
| `blog/recommendations.py` | 改为 deprecated shim |
| `ai_interview_backend/settings.py` | 加 `CHROMA_HOST/PORT` + `EMBEDDING_MODEL` |
| `.env` | `MINIMAX_MODEL=MiniMax-M3`、`CHROMA_PORT=8001` |
| `requirements.txt` | 加 `chromadb>=0.5.0`；`fastembed` 注释掉；移除 7 个 Google 包 |

### 前端
| 路径 | 改动 |
|---|---|
| `package.json` | 加 `@mediapipe/tasks-vision` + `@vladmandic/face-api`；移除 `face-api.js` + `onnxruntime-web` |
| `src/composables/useFaceApi.ts` | 重写为 MediaPipe 检测 + face-api 情绪混合管线 |
| `src/views/InterviewRoom.vue:206` | `sortedEmotions` 适配新数据形状 |
| `public/models/face_landmarker.task` | 新下载（3.6 MB） |
| `public/models/wasm/*.js + *.wasm` | 从 node_modules 拷贝（33 MB） |
| `public/models/README.md` | 更新下载指引（旧 face-api.js 权重清理脚本仍可用） |

---

## ⚠️ 注意事项

1. **MiniMax-M3 必须存在**：当前已经在 AIModel 表里（id=2，`is_default=True`），可以直接用
2. **json_schema 严格模式**：`_call_openai_api` 已实现自动降级（`BadRequestError` → `json_object`），即使模型不支持也不崩
3. **TF-IDF 在语料极少时召回质量有限**：建议至少积累 ~50 篇 published 文章后再观察推荐效果
4. **MediaPipe 浏览器首次加载 ~37MB**（3.6MB 模型 + 33MB WASM），可考虑加 `<link rel="modulepreload">` 预热
5. **Chroma 进程是前台运行**：用 `Ctrl+C` 会停；想后台稳定用建议装 Docker Desktop 后切到容器模式（`docker run -d -p 8001:8000 chromadb/chroma`）
6. **Celery 进程也是前台**：`Ctrl+C` 会停；生产用 supervisor / systemd / Windows Service 托管

---

## 🧪 端到端验证清单（你接下来可以试的）

```bash
# 后端日志检查
# 应该看到 "embed_post_task succeeded" 字样
tail -f "C:/Users/dlf/AppData/Local/Temp/claude/d--ai--gai/9b8ce40c-8056-4385-a3e7-5966afd2e673/tasks/bkhj9heh3.output"

# Chroma 健康
curl http://localhost:8001/api/v2/heartbeat

# 创建一篇博客测试 RAG
python manage.py shell -c "
from django.contrib.auth import get_user_model
from blog.models import Post, Category
from blog.rag import embed_post, recommend_posts
U = get_user_model()
admin = U.objects.filter(is_superuser=True).first()
cat, _ = Category.objects.get_or_create(slug='test', defaults={'name':'测试'})
p = Post.objects.create(title='测试博客', content='内容', author=admin, status='published', category=cat)
embed_post(p)
print('推荐:', recommend_posts(p.id))
"

# 前端 build
cd ai-interview-frontend && npm run build
```

如果还有问题，看每个组件的日志：
- Chroma → `bi2hpmets` task 输出
- Celery → `bkhj9heh3` task 输出
- Django → 终端 runserver 输出