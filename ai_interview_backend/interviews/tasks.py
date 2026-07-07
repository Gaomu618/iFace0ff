# ai-interview-backend/interviews/tasks.py

import logging

from celery import shared_task
from django.utils import timezone
from datetime import timedelta
from .models import InterviewSession

logger = logging.getLogger(__name__)


# @shared_task 装饰器让这个函数成为一个 Celery 任务，
# 并且它不依赖于任何特定的 Celery app 实例，可复用性好。
@shared_task(
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
    name="interviews.cleanup_stale_interviews",
)
def cleanup_stale_interviews():
    """
    一个定时任务，用于将超过半小时未活动的"进行中"面试标记为"已取消"。

    Sprint 3 改进：
    - print → logger（结构化、可聚合）
    - 加 autoretry + backoff，DB 抖动时自动重试 3 次
    - 批量更新后清掉对应用户的 cache 指针，避免 stale 缓存命中
    """
    timeout_threshold = timezone.now() - timedelta(minutes=30)

    stale_qs = InterviewSession.objects.filter(
        status=InterviewSession.Status.RUNNING,
        updated_at__lt=timeout_threshold,
    )

    if not stale_qs.exists():
        logger.info("cleanup_stale_interviews: 没有需要清理的超时会话")
        return "没有超时的面试会话。"

    # 取出会被取消的 user_id 用于清缓存
    affected_user_ids = list(stale_qs.values_list("user_id", flat=True).distinct())
    count = stale_qs.count()
    updated_count = stale_qs.update(
        status=InterviewSession.Status.CANCELED,
        finished_at=timezone.now(),
    )
    logger.info(
        "cleanup_stale_interviews: 已取消 %d / 候选 %d 个 RUNNING 会话 (users=%s)",
        updated_count, count, affected_user_ids[:10],
    )

    # 清掉受影响用户的"未完成面试"缓存指针，避免 stale 指针让路由守卫误判
    try:
        from django.core.cache import cache
        for uid in affected_user_ids:
            cache.delete(f"user_{uid}_unfinished_interview")
        logger.info("cleanup_stale_interviews: 已清 %d 个用户的缓存指针", len(affected_user_ids))
    except Exception as e:
        logger.exception("cleanup_stale_interviews: 清缓存失败: %s", e)

    return f"成功清理了 {updated_count} 个超时的面试会话。"