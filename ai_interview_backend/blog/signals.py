# ai-interview-backend/blog/signals.py

import logging
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .models import Post
from .tasks import generate_recommendations_for_post, embed_post_task

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Post)
def trigger_recommendation_generation(sender, instance, created, **kwargs):
    """
    当文章被创建或更新时，异步触发：
    1. 老的 tag-matching 推荐生成（保持兼容）
    2. 新的 ChromaDB embedding 入库（RAG）
    """
    if instance.status == 'published':
        logger.info("Post '%s' (id=%s) saved, triggering async tasks.", instance.title, instance.id)
        generate_recommendations_for_post.delay(instance.id)
        embed_post_task.delay(instance.id)


@receiver(post_delete, sender=Post)
def remove_post_embedding(sender, instance, **kwargs):
    """删除文章时同步清理 Chroma 中的 embedding，避免悬挂引用。"""
    try:
        from .rag import delete_post_embedding
        delete_post_embedding(instance.id)
    except Exception as exc:
        logger.warning("删除 Post %s embedding 失败: %s", instance.id, exc)