# ai_interview_backend/chat/middleware.py (Sprint 1: WS via subprotocol)

from django.db import close_old_connections
from django.core.cache import cache
from django.contrib.auth.models import AnonymousUser
from channels.db import database_sync_to_async
from urllib.parse import parse_qs


@database_sync_to_async
def get_user(user_id):
    from django.contrib.auth import get_user_model
    User = get_user_model()
    try:
        return User.objects.get(id=user_id)
    except User.DoesNotExist:
        return AnonymousUser()


class WsTokenAuthMiddleware:
    """
    Sprint 1 重构：
    - WebSocket 不再从 query string 读取 JWT（防代理日志/Referer 泄露）。
    - 通过 Sec-WebSocket-Protocol 传递一次性短期令牌（前端从 /auth/ws-token/ 拿到）。
    - 兼容旧版：从 query string 的 ?token= 仍然能工作，但只接受"ws_token:"前缀的 short token。
    """

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        close_old_connections()
        scope["user"] = AnonymousUser()

        # 1) 优先：Sec-WebSocket-Protocol 头
        # 浏览器 WebSocket API 允许通过第二个参数声明子协议，浏览器会原样回传到 header。
        # 约定：子协议格式 "ws-auth.v1, <token>"，浏览器要求 subprotocol 必须与 server 选中的匹配，
        # 所以我们读取第一个子协议作为 token（前端用 ws-auth.v1 命名）。
        token = None
        for sub in scope.get("subprotocols", []) or []:
            sub = sub.strip()
            if sub and sub != "ws-auth.v1":
                token = sub
                break
            # 同时也支持"ws-auth.v1 <token>"这种空格分隔（兼容性预留）
            if sub.startswith("ws-auth.v1 "):
                token = sub[len("ws-auth.v1 "):].strip()
                break

        # 2) 兜底：query string（不推荐，仅用于开发）
        if not token:
            query_string = scope.get("query_string", b"").decode("utf8", errors="ignore")
            qs = parse_qs(query_string)
            token = (qs.get("token") or [None])[0]

        if token:
            user_id = await self._resolve_token(token)
            if user_id:
                scope["user"] = await get_user(user_id)

        # 必须响应一个 subprotocol（握手协议要求），否则客户端会拒绝连接
        # 我们优先保留"ws-auth.v1"作为应用协议名
        chosen = "ws-auth.v1"
        # 包装 send，在握手响应时注入 subprotocol
        async def send_wrapper(message):
            if message.get("type") == "websocket.accept":
                message["subprotocol"] = chosen
            await send(message)

        return await self.inner(scope, receive, send_wrapper)

    @database_sync_to_async
    def _resolve_token(self, token: str):
        """根据 token 取 user_id 并立即删除（一次性）。"""
        if not token:
            return None
        # ws_token:<token> -> user_id
        user_id = cache.get(f"ws_token:{token}")
        if user_id:
            cache.delete(f"ws_token:{token}")
        return user_id
