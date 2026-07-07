# ai_interview_backend/users/cookie_auth.py
# Sprint 5: 自定义认证类，把 httpOnly cookie 里的 JWT 解析出来注入 request.user。
# 这样前端 axios 不需要在每个请求里手贴 Authorization 头。

from rest_framework_simplejwt.authentication import JWTAuthentication


class CookieJWTAuthentication(JWTAuthentication):
    """
    与默认 JWTAuthentication 行为完全一致，只是多了一个来源：
    1. 默认 `Authorization: Bearer <token>` 头（保留兼容）
    2. httpOnly cookie 中的 `ifaceoff_access`（Sprint 5 新增）
    """

    ACCESS_COOKIE_NAME = 'ifaceoff_access'

    def authenticate(self, request):
        # 1) 先尝试默认 header
        header_auth = super().authenticate(request)
        if header_auth is not None:
            return header_auth

        # 2) 再尝试 cookie
        raw_token = request.COOKIES.get(self.ACCESS_COOKIE_NAME)
        if not raw_token:
            return None

        validated_token = self.get_validated_token(raw_token)
        return self.get_user(validated_token), validated_token