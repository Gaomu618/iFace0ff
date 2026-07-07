import logging
import secrets

from allauth.socialaccount.models import SocialAccount
from django.contrib.auth import authenticate
from rest_framework import views, status, generics, permissions
from rest_framework.response import Response
from rest_framework import serializers
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
from django.conf import settings
from django.core.cache import cache
from .services import send_verification_code
from .models import User
from .serializers import UserRegisterSerializer, UserProfileSerializer, PasswordChangeSerializer
from .upload_validators import validate_avatar

logger = logging.getLogger(__name__)


# --- JWT cookie 工具（Sprint 1 安全加固） ---
ACCESS_COOKIE = 'ifaceoff_access'
REFRESH_COOKIE = 'ifaceoff_refresh'
ACCESS_MAX_AGE = 60 * 60 * 2          # 2h，与 SIMPLE_JWT 一致
REFRESH_MAX_AGE = 60 * 60 * 24 * 7    # 7d


def _set_jwt_cookies(response, access: str, refresh: str):
    """把 JWT 同时写入 httpOnly cookie。"""
    secure = not settings.DEBUG
    response.set_cookie(
        ACCESS_COOKIE, access,
        max_age=ACCESS_MAX_AGE, httponly=True, secure=secure, samesite='Lax', path='/',
    )
    response.set_cookie(
        REFRESH_COOKIE, refresh,
        max_age=REFRESH_MAX_AGE, httponly=True, secure=secure, samesite='Lax', path='/',
    )


def _clear_jwt_cookies(response):
    response.delete_cookie(ACCESS_COOKIE, path='/')
    response.delete_cookie(REFRESH_COOKIE, path='/')


# --- 验证码发送 ---
class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField(required=True)

class SendCodeThrottle(ScopedRateThrottle):
    """对发送验证码接口做 IP 级别限流，DRF ScopedRateThrottle 会按 scope='send_code' 查找速率。"""
    scope = 'send_code'

class SendCodeView(views.APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [SendCodeThrottle]
    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']
        # 取客户端 IP（兼容 X-Forwarded-For）
        xff = request.META.get('HTTP_X_FORWARDED_FOR', '')
        ip = (xff.split(',')[0].strip() if xff else request.META.get('REMOTE_ADDR', '')) or ''
        try:
            ok = send_verification_code(email, ip=ip)
        except ValueError as e:
            # 限流命中
            return Response({"error": str(e)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        if ok:
            return Response({"message": "验证码已成功发送，请注意查收。"}, status=status.HTTP_200_OK)
        else:
            return Response({"error": "邮件发送失败，请稍后再试或联系管理员。"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

# --- 用户注册 ---
class RegisterThrottle(ScopedRateThrottle):
    scope = 'login'

class UserRegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = UserRegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegisterThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        # 注册成功直接颁发 token，写入 httpOnly cookie
        refresh = RefreshToken.for_user(user)
        resp = Response(
            {
                'user': UserProfileSerializer(user, context={'request': request}).data,
                'access': str(refresh.access_token),
                'refresh': str(refresh),
            },
            status=status.HTTP_201_CREATED,
        )
        _set_jwt_cookies(resp, str(refresh.access_token), str(refresh))
        return resp


class TokenRefreshCookieView(views.APIView):
    """通过 refresh cookie 换新 access。前端在收到 401 时调用。"""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegisterThrottle]

    def post(self, request, *args, **kwargs):
        refresh_token = request.COOKIES.get(REFRESH_COOKIE) or request.data.get('refresh')
        if not refresh_token:
            return Response({"error": "缺少 refresh token"}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            refresh = RefreshToken(refresh_token)
            new_access = str(refresh.access_token)
        except (TokenError, InvalidToken):
            _clear_jwt_cookies(Response())
            return Response({"error": "refresh token 无效或已过期"}, status=status.HTTP_401_UNAUTHORIZED)
        resp = Response({"access": new_access}, status=status.HTTP_200_OK)
        _set_jwt_cookies(resp, new_access, refresh_token)
        return resp


class LogoutView(views.APIView):
    """
    Sprint 3 登出：
    - 把当前 refresh token 加入 blacklist，使 refresh 不再可用
    - 由于 access token 是 stateless 的，无法直接吊销；客户端必须丢弃 cookie 才能"看似登出"。
    - 清空 cookie 即可；攻击者即便复制了旧的 cookie 也无法再用 refresh 续命。
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        refresh_token = request.COOKIES.get(REFRESH_COOKIE)
        blacklisted = False
        if refresh_token:
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()
                blacklisted = True
            except (TokenError, InvalidToken) as e:
                logger.info("LogoutView: refresh token 已失效: %s", e)
            except Exception as e:
                logger.exception("LogoutView: blacklist 失败: %s", e)
        resp = Response(
            {"message": "已登出", "refresh_blacklisted": blacklisted},
            status=status.HTTP_200_OK,
        )
        _clear_jwt_cookies(resp)
        return resp


class WsTokenView(views.APIView):
    """返回一个短期（默认 60s）且一次性使用的 WebSocket 令牌。
    WebSocket 无法直接读取 httpOnly cookie，所以前端在建立 WS 前先来这里换一次性令牌。
    令牌在 Redis 中按 token→user_id 存储，TTL 后自动失效。
    配合 ASGI 端的 WsTokenAuthMiddleware 使用 subprotocol 头传递。"""
    permission_classes = [permissions.IsAuthenticated]

    WS_TOKEN_TTL = 60  # 秒

    def get(self, request, *args, **kwargs):
        token = secrets.token_urlsafe(32)
        cache.set(f"ws_token:{token}", request.user.id, timeout=self.WS_TOKEN_TTL)
        return Response({"token": token, "ttl": self.WS_TOKEN_TTL}, status=status.HTTP_200_OK)


class CookieLoginView(views.APIView):
    """
    Sprint 5 修复：把 simplejwt 的 TokenObtainPairView 包一层，
    登录成功后**同时**返回 access/refresh 在 body 里 + Set-Cookie 到 httpOnly cookie。
    不再依赖 dj-rest-auth 默认行为（它的 login 视图在 Sprint 1 重构时已被我们替换掉）。

    URL: POST /api/v1/auth/login/
    Body: {"email": "...", "password": "..."}
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [RegisterThrottle]

    def post(self, request, *args, **kwargs):
        email = (request.data.get('email') or '').strip().lower()
        password = request.data.get('password') or ''
        if not email or not password:
            return Response({"detail": "请提供邮箱和密码。"}, status=status.HTTP_400_BAD_REQUEST)

        # Django 的 authenticate 通过 USERNAME_FIELD (email) 查找
        user = authenticate(request, username=email, password=password)
        if user is None:
            # 软删用户故意拒绝登录
            return Response({"detail": "No active account found with the given credentials"},
                            status=status.HTTP_401_UNAUTHORIZED)
        if not user.is_active:
            return Response({"detail": "账号已被禁用。"}, status=status.HTTP_401_UNAUTHORIZED)

        refresh = RefreshToken.for_user(user)
        access = refresh.access_token
        resp = Response({
            "access": str(access),
            "refresh": str(refresh),
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
            },
        }, status=status.HTTP_200_OK)
        _set_jwt_cookies(resp, str(access), str(refresh))
        return resp

# --- 个人信息管理 ---
class UserProfileView(generics.RetrieveUpdateAPIView):
    queryset = User.objects.all()
    serializer_class = UserProfileSerializer
    permission_classes = [permissions.IsAuthenticated]
    def get_object(self):
        return self.request.user

# --- 头像上传 ---
class AvatarUploadView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    def post(self, request, *args, **kwargs):
        file_obj = request.FILES.get('avatar')
        if not file_obj:
            return Response({'error': '没有提供头像文件'}, status=status.HTTP_400_BAD_REQUEST)
        # Sprint 3: 严格 MIME + magic-bytes 校验，挡掉 .html/.svg/.js 等伪装头像
        try:
            validate_avatar(file_obj)
        except (serializers.ValidationError, Exception) as e:
            # ValidationError / 其他错误统一转 400
            msg = str(e)
            if hasattr(e, 'messages'):
                msg = '; '.join(e.messages)
            logger.warning("头像上传被拒: %s (user=%s, name=%s)", msg, request.user.id, file_obj.name)
            return Response({'error': f'头像校验失败: {msg}'}, status=status.HTTP_400_BAD_REQUEST)
        user = request.user
        user.avatar = file_obj
        user.save()
        return Response({'avatar_url': user.avatar.url}, status=status.HTTP_200_OK)

# --- 【核心修正】确保密码修改视图在这里定义 ---
class PasswordChangeView(generics.GenericAPIView):
    """
    处理用户设置/修改密码。
    POST /api/v1/auth/password/change/
    """
    serializer_class = PasswordChangeSerializer
    permission_classes = [permissions.IsAuthenticated]
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({"message": "密码已成功更新。"}, status=status.HTTP_200_OK)


# 【新增】手动处理解绑的 API 视图
class SocialAccountDisconnectView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, *args, **kwargs):
        # account_id 将从 URL 中捕获
        account_id = self.kwargs.get('account_id')
        if not account_id:
            return Response({"error": "Account ID not provided."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # 确保用户只能解绑自己的社交账户
            social_account = SocialAccount.objects.get(id=account_id, user=request.user)
            social_account.delete()
            return Response({"message": "账户已成功解绑。"}, status=status.HTTP_200_OK)
        except SocialAccount.DoesNotExist:
            return Response({"error": "请求的社交账户不存在或不属于您。"}, status=status.HTTP_404_NOT_FOUND)