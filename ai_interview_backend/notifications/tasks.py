import logging

from celery import shared_task
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from .models import Notification

logger = logging.getLogger(__name__)


def _resolve_content_type(ct_id):
    """根据 content_type id 解析出 ContentType，找不到则返回 None。"""
    if not ct_id:
        return None
    try:
        return ContentType.objects.get_for_id(ct_id)
    except ContentType.DoesNotExist:
        logger.warning("create_notification_task: 找不到 ContentType id=%s", ct_id)
        return None


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def create_notification_task(
    self,
    recipient_id,
    actor_ct_id,
    actor_id,
    verb,
    **kwargs,
):
    """
    异步创建一条通知。

    必填参数：
        recipient_id: 接收者用户 id
        actor_ct_id: 触发者模型的 ContentType id
        actor_id:    触发者对象 id
        verb:        通知动作类型，对应 Notification.VerbChoices

    可选 kwargs（GenericForeignKey 字段）：
        target_ct_id / target_id: 目标对象（如被评论的文章）
        action_object_ct_id / action_object_id: 动作对象（如具体的评论）
        recipient: 兼容旧调用方传入 recipient 字典的情况（忽略）
    """
    try:
        actor_ct = _resolve_content_type(actor_ct_id)
        target_ct = _resolve_content_type(kwargs.get('target_ct_id'))
        action_object_ct = _resolve_content_type(kwargs.get('action_object_ct_id'))

        if actor_ct is None or actor_id in (None, ''):
            logger.error(
                "create_notification_task: 缺少必要参数 recipient=%s actor_ct=%s actor_id=%s verb=%s",
                recipient_id, actor_ct_id, actor_id, verb,
            )
            return {"success": False, "error": "missing actor"}

        with transaction.atomic():
            notification = Notification.objects.create(
                recipient_id=recipient_id,
                actor_content_type=actor_ct,
                actor_object_id=str(actor_id),
                verb=verb,
                target_content_type=target_ct,
                target_object_id=str(kwargs.get('target_id')) if target_ct else None,
                action_object_content_type=action_object_ct,
                action_object_object_id=str(kwargs.get('action_object_id')) if action_object_ct else None,
            )
        logger.info(
            "create_notification_task: 已创建通知 id=%s recipient=%s verb=%s",
            notification.id, recipient_id, verb,
        )
        return {"success": True, "notification_id": notification.id}
    except Exception as exc:  # noqa: BLE001 - Celery 重试需要捕获最宽泛异常
        logger.exception("create_notification_task 执行失败，准备重试: %s", exc)
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=30)
        return {"success": False, "error": str(exc)}