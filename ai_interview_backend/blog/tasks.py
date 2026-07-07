# ai-interview-backend/blog/tasks.py
import logging
from celery import shared_task
from django.utils import timezone
from django.core.cache import cache

from .models import Post, DailyPostStats
from .rag import recommend_posts, embed_post

logger = logging.getLogger(__name__)


@shared_task
def record_daily_stats():
    today = timezone.now().date()
    posts = Post.objects.all()

    for post in posts:
        DailyPostStats.objects.update_or_create(
            post=post,
            date=today,
            defaults={
                'views': post.view_count,
                'likes': post.like_count
            }
        )
    return f"Successfully recorded daily stats for {posts.count()} posts on {today}."


@shared_task
def generate_recommendations_for_post(post_id: int):
    """
    为单篇文章生成推荐并存入 Redis 缓存。
    升级 2026-06：底层 recommend_posts 切到 ChromaDB 向量检索。
    """
    try:
        post = Post.objects.get(id=post_id)
        recommended_ids = recommend_posts(post_id, top_n=5)

        cache_key = f"recommendations:{post_id}"
        cache.set(cache_key, recommended_ids, timeout=86400)

        return f"Successfully generated recommendations for Post ID {post_id}"
    except Post.DoesNotExist:
        return f"Post with ID {post_id} not found."


@shared_task(
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=60,
    max_retries=3,
)
def embed_post_task(post_id: int):
    """
    把单篇文章的标题+摘要+正文 embedding 入 Chroma。
    失败自动重试 3 次（指数退避）。
    """
    try:
        post = Post.objects.get(id=post_id)
    except Post.DoesNotExist:
        logger.warning("embed_post_task: Post %s 不存在", post_id)
        return f"Post {post_id} not found"
    embed_post(post)
    return f"Embedded Post {post_id}"