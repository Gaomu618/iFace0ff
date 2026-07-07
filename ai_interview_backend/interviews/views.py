# ai_interview_backend/interviews/views.py

import logging

from django.db import transaction
from django.utils import timezone
from django.http import StreamingHttpResponse
from django.core.cache import cache
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView
from resumes.models import Resume
from .models import InterviewSession, InterviewQuestion
from .serializers import InterviewSessionSerializer, StartInterviewSerializer, SubmitAnswerSerializer, FinishInterviewSerializer
from .ai_services import (
    generate_first_question,
    analyze_answer,
    generate_next_question_stream,
    generate_final_report,
    analyze_resume_against_jd,
    polish_description_by_ai,
    generate_resume_by_ai,
    generate_reference_answer_for_question
)
from urllib.parse import quote
from reports.models import ResumeAnalysisReport
from reports.serializers import ResumeAnalysisReportSerializer

logger = logging.getLogger(__name__)

def format_resume_to_text(resume: Resume) -> str:
    """
    一个统一的函数，从任何类型的 Resume 实例中提取纯文本内容。
    """
    # 优先级 1: 新的 content_json (无论是对象还是数组)
    if resume.content_json:
        components = []
        # 兼容新的二维布局对象
        if isinstance(resume.content_json, dict) and 'main' in resume.content_json:
            components.extend(resume.content_json.get('sidebar', []))
            components.extend(resume.content_json.get('main', []))
        # 兼容旧的一维数组
        elif isinstance(resume.content_json, list):
            components = resume.content_json

        all_text = []
        for module in components:
            if not module or not isinstance(module, dict): continue
            props = module.get('props', {})
            if not props or not isinstance(props, dict): continue

            all_text.append(f"\n--- {props.get('title', module.get('title', ''))} ---\n")

            # 提取简单 props
            for key, value in props.items():
                if isinstance(value, str) and key not in ['title', 'layoutZone', 'titleStyle']:
                    all_text.append(value)

            # 提取列表型 props
            for list_key in ['items', 'educations', 'experiences', 'projects', 'skills']:
                if list_key in props and isinstance(props[list_key], list):
                    for item in props[list_key]:
                        if not item or not isinstance(item, dict): continue
                        item_texts = []
                        for item_key, item_value in item.items():
                            if isinstance(item_value, str) and item_key != 'id':
                                item_texts.append(item_value)
                        all_text.append(" ".join(item_texts))

        return "\n".join(filter(None, all_text))

    # 优先级 2: 文件简历的解析内容
    if resume.parsed_content:
        return resume.parsed_content

    # 优先级 3: 旧版的、基于模型字段的在线简历
    # (这个逻辑可以逐步废弃，但为了兼容性暂时保留)
    if resume.status in [Resume.Status.DRAFT, Resume.Status.PUBLISHED]:
        parts = []
        if resume.full_name: parts.append(f"姓名: {resume.full_name}")
        if resume.job_title: parts.append(f"期望职位: {resume.job_title}")
        if resume.summary: parts.append(f"\n个人总结:\n{resume.summary}")
        return "\n".join(parts)

    return ""


def get_user_cache_key(user):
    return f"user_{user.id}_unfinished_interview"


class InterviewSessionViewSet(viewsets.ModelViewSet):
    queryset = InterviewSession.objects.all()
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = InterviewSessionSerializer

    def get_queryset(self):
        return InterviewSession.objects.filter(user=self.request.user)

    @action(detail=False, methods=['get'], url_path='check-unfinished')
    def check_unfinished(self, request):
        cache_key = get_user_cache_key(request.user)
        session_id = cache.get(cache_key)
        if session_id:
            try:
                session = InterviewSession.objects.get(id=session_id, user=request.user,
                                                       status=InterviewSession.Status.RUNNING)
                return Response(
                    {"has_unfinished": True, "session_id": session.id, "job_position": session.job_position, },
                    status=status.HTTP_200_OK)
            except InterviewSession.DoesNotExist:
                cache.delete(cache_key)
        return Response({"has_unfinished": False}, status=status.HTTP_200_OK)

    @action(detail=False, methods=['post'], url_path='abandon-unfinished')
    def abandon_unfinished(self, request):
        """兼容老接口：通过 Redis 缓存找当前进行中的面试并取消。
        新流程请用 POST /interviews/<id>/cancel/。
        """
        cache_key = get_user_cache_key(request.user)
        session_id = cache.get(cache_key)
        if session_id:
            try:
                session = InterviewSession.objects.get(id=session_id, user=request.user)
                session.status = InterviewSession.Status.CANCELED
                session.save()
                cache.delete(cache_key)
                return Response({"message": "面试已放弃", "abandoned": True}, status=status.HTTP_200_OK)
            except InterviewSession.DoesNotExist:
                cache.delete(cache_key)
        # 【修复】原本返回 404 是语义错误；"没东西可放弃" 应该是 200
        return Response({"message": "没有需要放弃的面试", "abandoned": False}, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='cancel')
    def cancel_session(self, request, pk=None):
        """【新增】按 session id 取消指定面试（不再依赖 Redis 缓存）。
        前端 History 页面逐行"放弃面试"按钮调用此接口。
        """
        try:
            session = self.get_queryset().get(pk=pk)
        except InterviewSession.DoesNotExist:
            return Response({"detail": "面试不存在"}, status=status.HTTP_404_NOT_FOUND)
        if session.user_id != request.user.id:
            return Response({"detail": "无权操作该面试"}, status=status.HTTP_403_FORBIDDEN)
        if session.status == InterviewSession.Status.FINISHED:
            return Response({"detail": "面试已完成，无法取消", "abandoned": False}, status=status.HTTP_400_BAD_REQUEST)
        session.status = InterviewSession.Status.CANCELED
        session.save(update_fields=['status', 'updated_at'])
        # 顺手清掉缓存指针，避免路由守卫下次又把它当"未完成"
        cache.delete(get_user_cache_key(request.user))
        return Response({"message": "面试已放弃", "abandoned": True, "session_id": session.id}, status=status.HTTP_200_OK)

    @action(detail=False, methods=['post'], url_path='start')
    def start_interview(self, request):
        """
        Sprint 2 安全加固：
        - 用 `SELECT ... FOR UPDATE` 锁住"该用户所有 RUNNING 会话"，
          防止双击/多 tab 创建多个 RUNNING 会话（之前只查 Redis 缓存，被绕过）。
        - 整个 create 流程在 transaction.atomic 内；任意一步失败都回滚。
        """
        force_start = request.query_params.get('force', 'false').lower() == 'true'
        cache_key = get_user_cache_key(request.user)

        serializer = StartInterviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job_position = serializer.validated_data['job_position']
        resume_id = serializer.validated_data.get('resume_id')
        question_count = serializer.validated_data.get('question_count')
        recording_enabled = serializer.validated_data.get('recording_enabled', False)

        with transaction.atomic():
            # 1) 行锁查询当前用户所有 RUNNING 会话
            running_sessions = list(
                InterviewSession.objects.select_for_update()
                .filter(user=request.user, status=InterviewSession.Status.RUNNING)
            )
            if running_sessions and not force_start:
                # 409 + 旧会话 id（前端可选择继续或强制开始）
                return Response(
                    {"error": "您有正在进行的面试", "session_id": str(running_sessions[0].id)},
                    status=status.HTTP_409_CONFLICT,
                )

            # 2) 强制开始时，把旧的 RUNNING 会话标记为 CANCELED
            if running_sessions:
                ids = [s.id for s in running_sessions]
                InterviewSession.objects.filter(id__in=ids).update(
                    status=InterviewSession.Status.CANCELED,
                    finished_at=timezone.now(),
                )
                logger.info("start_interview(force=True): 取消了 %d 个旧 RUNNING 会话", len(ids))

            # 3) 解析简历（必须在锁内完成，避免拿到已被取消的会话引用）
            resume_text = ""
            resume_instance = None
            if resume_id:
                try:
                    resume_instance = Resume.objects.get(id=resume_id, user=request.user)
                    resume_text = format_resume_to_text(resume_instance)
                except Resume.DoesNotExist:
                    return Response({"error": "简历不存在"}, status=status.HTTP_404_NOT_FOUND)

            # 4) 创建新会话
            session = InterviewSession.objects.create(
                user=request.user, job_position=job_position, resume=resume_instance,
                question_count=question_count, status=InterviewSession.Status.RUNNING,
                started_at=timezone.now(), recording_enabled=recording_enabled,
            )

        # 5) 锁外做 AI 调用（避免长事务）
        first_question_text = generate_first_question(job_position, request.user, resume_text)
        with transaction.atomic():
            InterviewQuestion.objects.create(
                session=session, question_text=first_question_text, sequence=1,
            )

        cache.set(cache_key, str(session.id), timeout=7200)
        session_data = self.get_serializer(instance=session).data
        return Response(session_data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='submit-answer-stream')
    def submit_answer_stream(self, request, pk=None):
        """
        Sprint 2 安全加固：
        - 用 select_for_update 锁住 session；状态不在 RUNNING 直接拒绝。
        - AI 流式追问：先在视图里调用 LLM 流，**先持久化下一题（is_streamed=True）再 yield**，
          防止客户端中途断开导致问题丢失。
        """
        # 1) 锁住 session
        with transaction.atomic():
            try:
                session = InterviewSession.objects.select_for_update().get(
                    pk=pk, user=request.user,
                )
            except InterviewSession.DoesNotExist:
                return Response({"detail": "面试不存在"}, status=status.HTTP_404_NOT_FOUND)
            if session.status != InterviewSession.Status.RUNNING:
                return Response({"error": "面试已结束或已取消。"}, status=status.HTTP_400_BAD_REQUEST)

            serializer = SubmitAnswerSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            question_id = serializer.validated_data['question_id']
            answer_text = serializer.validated_data['answer_text']
            analysis_data = serializer.validated_data.get('analysis_data')

            try:
                current_question = session.questions.select_for_update().get(id=question_id)
            except InterviewQuestion.DoesNotExist:
                return Response({"error": "问题不存在"}, status=status.HTTP_404_NOT_FOUND)

            # 幂等性：如果已经回答过，直接复用之前的反馈（避免网络重试导致双倍 LLM 成本）
            already_answered = current_question.answered_at is not None and current_question.answer_text
            if already_answered and current_question.answer_text == answer_text:
                feedback_text = (current_question.ai_feedback or {}).get('feedback', '')
                answered_count = session.questions.filter(answered_at__isnull=False).count()
                if answered_count >= session.question_count:
                    return Response({"feedback": feedback_text, "interview_finished": True}, status=status.HTTP_200_OK)
                # 走到下面继续推流

            current_question.answer_text = answer_text
            current_question.answered_at = timezone.now()
            if analysis_data and isinstance(analysis_data, list):
                current_question.analysis_data = [
                    {'timestamp': frame.get('timestamp'), 'emotions': frame.get('emotions')}
                    for frame in analysis_data
                ]

            cache.touch(get_user_cache_key(request.user), timeout=7200)

            if not already_answered:
                feedback_text = analyze_answer(
                    session.job_position, current_question.question_text, answer_text, request.user,
                )
                current_question.ai_feedback = {"feedback": feedback_text}
                # 只更新必要字段，避免覆盖 audio_url/score/evaluated_at
                current_question.save(update_fields=['answer_text', 'answered_at', 'analysis_data', 'ai_feedback'])
            else:
                current_question.save(update_fields=['answer_text', 'answered_at', 'analysis_data'])

            answered_count = session.questions.filter(answered_at__isnull=False).count()
            if answered_count >= session.question_count:
                # 最后一题：保持 RUNNING 状态，提示客户端去调 /finish/ 拿报告
                return Response({"feedback": feedback_text, "interview_finished": True}, status=status.HTTP_200_OK)

            history = [{'question': q.question_text, 'answer': q.answer_text} for q in
                       session.questions.filter(answered_at__isnull=False).order_by('sequence')]

        # 锁外推流。问题入库先做（用占位 + 后续 update），保证客户端断开后问题仍然存在。
        # 收集完整流式输出再写库
        def stream_response_generator():
            question_buffer = []
            try:
                stream = generate_next_question_stream(session.job_position, history, request.user)
                for chunk in stream:
                    question_buffer.append(chunk)
                    yield chunk
            except GeneratorExit:
                # 客户端断开：把已收到的部分先落库，避免整题丢失
                logger.warning("submit_answer_stream: 客户端断开，已缓冲 %d 字节", len("".join(question_buffer)))
            except Exception as e:
                logger.exception("submit_answer_stream: LLM 流式调用失败: %s", e)
            finally:
                full = "".join(question_buffer).strip()
                if full:
                    with transaction.atomic():
                        # 拿到当前 count 防 sequence 撞号
                        current_seq = session.questions.count() + 1
                        InterviewQuestion.objects.create(
                            session=session, question_text=full, sequence=current_seq,
                        )

        response = StreamingHttpResponse(stream_response_generator(), content_type='text/plain; charset=utf-8')
        response['X-Feedback'] = quote(feedback_text)
        response['Access-Control-Expose-Headers'] = 'X-Feedback'
        return response

    @action(detail=True, methods=['post'], url_path='finish')
    def finish_interview(self, request, pk=None):
        """
        Sprint 2 安全加固：
        - select_for_update 锁住 session
        - 状态机守卫：仅允许 RUNNING -> FINISHED；CANCELED 会话拒绝生成报告
        - 用 cache.add() 互斥锁避免两次 finish 同时跑双倍 LLM 成本
        - report 已存在则直接返回（避免重写）
        """
        cache_key = get_user_cache_key(request.user)
        finish_lock_key = f"interview_finish_lock:{pk}"
        # 60s 互斥锁：如果另一个请求已经在跑，直接返回旧 report（如果有）或友好错误
        if not cache.add(finish_lock_key, request.user.id, timeout=60):
            logger.warning("finish_interview: 互斥锁命中, session=%s, user=%s", pk, request.user.id)
            try:
                existing = InterviewSession.objects.get(pk=pk, user=request.user)
                if existing.report:
                    return Response(existing.report, status=status.HTTP_200_OK)
            except InterviewSession.DoesNotExist:
                pass
            return Response({"error": "报告正在生成中，请稍后再试。"}, status=status.HTTP_409_CONFLICT)

        try:
            with transaction.atomic():
                try:
                    session = InterviewSession.objects.select_for_update().get(
                        pk=pk, user=request.user,
                    )
                except InterviewSession.DoesNotExist:
                    return Response({"detail": "面试不存在"}, status=status.HTTP_404_NOT_FOUND)

                # 状态守卫
                if session.status == InterviewSession.Status.FINISHED and session.report:
                    return Response(session.report, status=status.HTTP_200_OK)
                if session.status == InterviewSession.Status.CANCELED:
                    return Response(
                        {"error": "面试已取消，无法生成报告。"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if session.status != InterviewSession.Status.RUNNING:
                    return Response(
                        {"error": f"非法状态: {session.status}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                # 释放缓存指针（先于 LLM 调用，避免 finish 期间用户再触发 check_unfinished 看到旧指针）
                cache.delete(cache_key)

                history = []
                answered_questions = session.questions.filter(answered_at__isnull=False).order_by('sequence')
                for q in answered_questions:
                    history.append({
                        'question': q.question_text,
                        'answer': q.answer_text,
                        'analysis_data': q.analysis_data,
                    })
                if not history:
                    return Response({"error": "没有有效的问答记录，无法生成报告"},
                                    status=status.HTTP_400_BAD_REQUEST)

                # 复制出 session 的快照（避免长事务持锁）— 实际 LLM 在锁外跑
                job_position = session.job_position
                session_id = session.id
                session_pk = session.pk
                recording_enabled = session.recording_enabled
                resume_instance = session.resume

            # 锁外跑 LLM（耗时 10-30s）
            resume_text = format_resume_to_text(resume_instance) if resume_instance else None
            report_data = generate_final_report(
                job_position=job_position,
                interview_history=history,
                user=request.user,
                resume_text=resume_text,
            )

            with transaction.atomic():
                # 重新拿锁（防止用户取消了、或另一路 finish 抢到）
                session = InterviewSession.objects.select_for_update().get(pk=session_pk, user=request.user)
                if session.status == InterviewSession.Status.FINISHED and session.report:
                    # 别人已经写完，直接返回
                    return Response(session.report, status=status.HTTP_200_OK)
                session.report = report_data
                session.status = InterviewSession.Status.FINISHED
                session.finished_at = timezone.now()

                if recording_enabled:
                    finish_serializer = FinishInterviewSerializer(data=request.data)
                    if finish_serializer.is_valid():
                        video_upload_id = finish_serializer.validated_data.get('video_upload_id')
                        recording_data = finish_serializer.validated_data.get('recording_data')
                        if video_upload_id:
                            try:
                                from video_uploads.models import FileUploadTask
                                upload_task = FileUploadTask.objects.get(id=video_upload_id, user=request.user)
                                session.video_upload_task = upload_task
                            except FileUploadTask.DoesNotExist:
                                logger.warning("[finish] FileUploadTask 不存在: %s", video_upload_id)
                        elif recording_data:
                            from video_uploads.models import FileUploadTask
                            upload_task = FileUploadTask.objects.create(
                                user=request.user,
                                file_identifier=recording_data.get('file_identifier'),
                                file_name=f"interview_{session.id}.mp4",
                                file_size=recording_data.get('file_size'),
                                total_chunks=recording_data.get('total_chunks'),
                                chunk_size=recording_data.get('chunk_size', 5 * 1024 * 1024),
                                status=FileUploadTask.Status.UPLOADING,
                            )
                            session.video_upload_task = upload_task

                session.save()

            response_data = report_data.copy()
            response_data['recording_enabled'] = session.recording_enabled
            if session.video_upload_task:
                response_data['video_upload_task_id'] = str(session.video_upload_task.id)
            return Response(response_data, status=status.HTTP_200_OK)
        finally:
            cache.delete(finish_lock_key)

        # --- [核心新增] 新增一个 action 用于获取 AI 参考答案 ---

    @action(detail=False, methods=['get'], url_path=r'questions/(?P<question_pk>\d+)/reference-answer')
    def get_reference_answer(self, request, question_pk=None):
        try:
            question = InterviewQuestion.objects.get(pk=question_pk, session__user=request.user)
        except InterviewQuestion.DoesNotExist:
            return Response({"error": "问题不存在或您没有权限访问"}, status=status.HTTP_404_NOT_FOUND)

        # 尝试从缓存获取
        cache_key = f"ref_answer_{question_pk}"
        cached_answer = cache.get(cache_key)
        if cached_answer:
            return Response({"answer": cached_answer}, status=status.HTTP_200_OK)

        # 获取简历文本
        resume_text = None
        if question.session.resume:
            resume_text = format_resume_to_text(question.session.resume)

        # 调用新的 AI 服务
        reference_answer = generate_reference_answer_for_question(
            job_position=question.session.job_position,
            question=question.question_text,
            user=request.user,
            resume_text=resume_text
        )

        # 存入缓存，有效期 1 小时
        cache.set(cache_key, reference_answer, timeout=3600)

        return Response({"answer": reference_answer}, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'], url_path='recording')
    def get_recording(self, request, pk=None):
        session = self.get_object()
        
        if not session.recording_enabled:
            return Response({
                'has_recording': False,
                'recording_enabled': False,
                'status': None,
                'progress': 0,
                'video_url': None,
                'error_message': None
            }, status=status.HTTP_200_OK)
        
        if not session.video_upload_task:
            return Response({
                'has_recording': True,
                'recording_enabled': True,
                'status': 'pending',
                'progress': 0,
                'video_url': None,
                'error_message': None
            }, status=status.HTTP_200_OK)
        
        upload_task = session.video_upload_task
        
        status_map = {
            'pending': 'pending',
            'uploading': 'uploading', 
            'merging': 'transcoding',
            'merged': 'completed',
            'completed': 'completed',
            'failed': 'failed'
        }
        
        video_status = status_map.get(upload_task.status, 'pending')
        video_url = None
        progress = 100 if upload_task.status in ['merged', 'completed'] else (getattr(upload_task, 'progress_percent', 0) or 0)
        
        if hasattr(upload_task, 'transcode_task') and upload_task.transcode_task:
            transcode_task = upload_task.transcode_task
            if transcode_task.status == 'processing':
                video_status = 'transcoding'
                progress = transcode_task.progress or 0
            elif transcode_task.status == 'completed':
                video_status = 'completed'
                progress = 100
                if transcode_task.transcoded_file:
                    video_url = request.build_absolute_uri(
                        transcode_task.transcoded_file.replace('\\', '/').replace('media/', '/media/')
                    )
            elif transcode_task.status == 'failed':
                video_status = 'failed'
        
        if not video_url and upload_task.merged_file_path:
            import os
            if os.path.exists(upload_task.merged_file_path):
                video_url = request.build_absolute_uri(
                    upload_task.merged_file_path.replace('\\', '/').replace('media/', '/media/')
                )
        
        response_data = {
            'has_recording': True,
            'recording_enabled': True,
            'status': video_status,
            'progress': progress,
            'video_url': video_url,
            'error_message': None
        }
        
        return Response(response_data, status=status.HTTP_200_OK)


class PolishDescriptionView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        original_html = request.data.get('html_content')
        job_position = request.data.get('job_position')

        if not original_html:
            return Response({'error': '缺少 html_content 字段'}, status=status.HTTP_400_BAD_REQUEST)

        polished_html = polish_description_by_ai(
            original_html=original_html,
            user=request.user,
            job_position=job_position
        )

        return Response({'polished_html': polished_html}, status=status.HTTP_200_OK)


class ResumeAnalysisView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        resume_id = request.data.get('resume_id')
        jd_text = request.data.get('jd_text')

        if not resume_id or not jd_text:
            return Response({'error': '必须提供 resume_id 和 jd_text 字段'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            resume_instance = Resume.objects.get(id=resume_id, user=request.user)
            resume_text = format_resume_to_text(resume_instance)
            if not resume_text.strip():
                return Response({'error': '无法从该简历中提取有效文本内容'}, status=status.HTTP_400_BAD_REQUEST)
        except Resume.DoesNotExist:
            return Response({'error': '简历不存在'}, status=status.HTTP_404_NOT_FOUND)

        # 1. 调用AI服务
        analysis_report_data = analyze_resume_against_jd(
            resume_text=resume_text,
            jd_text=jd_text,
            user=request.user
        )

        if "error" in analysis_report_data:
            return Response(analysis_report_data, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # 2. 【核心修改】将报告存入数据库
        try:
            new_report = ResumeAnalysisReport.objects.create(
                user=request.user,
                resume=resume_instance,
                jd_text=jd_text,
                report_data=analysis_report_data,
                overall_score=analysis_report_data.get('overall_score', 0)
            )
        except Exception as e:
            return Response({'error': f'保存分析报告失败: {e}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # 3. 序列化并返回新创建的报告对象
        serializer = ResumeAnalysisReportSerializer(new_report)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class GenerateResumeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        name = request.data.get('name')
        position = request.data.get('position')
        experience_years = request.data.get('experience_years')
        keywords = request.data.get('keywords', '')

        if not all([name, position, experience_years]):
            return Response({'error': '姓名、岗位和工作年限为必填项'}, status=status.HTTP_400_BAD_REQUEST)

        resume_json = generate_resume_by_ai(
            name, position, experience_years, keywords, request.user
        )

        if 'error' in resume_json:
            return Response(resume_json, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(resume_json, status=status.HTTP_200_OK)