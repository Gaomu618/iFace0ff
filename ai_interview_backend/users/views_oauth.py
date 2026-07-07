import os
import logging
import secrets

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from allauth.socialaccount.providers.github.views import GitHubOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from allauth.socialaccount.models import SocialAccount, SocialToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.throttling import ScopedRateThrottle
from requests.exceptions import HTTPError
from django.contrib.auth import get_user_model
import requests

User = get_user_model()
logger = logging.getLogger(__name__)

# OAuth state 在 session 里保存的 key
OAUTH_STATE_SESSION_KEY = 'oauth_state'
# 允许的 callback 域名（仅在生产环境校验时使用；列表匹配方式）
ALLOWED_CALLBACK_DOMAINS = ['localhost', '127.0.0.1']


class _OAuthThrottle(ScopedRateThrottle):
    scope = 'oauth'


def _is_callback_allowed(callback_url: str) -> bool:
    """校验 callback_url 域名是否在白名单内（防止 env 被改后任意跳转）。"""
    try:
        from urllib.parse import urlparse
        host = (urlparse(callback_url).hostname or '').lower()
    except Exception:
        return False
    return any(host == d or host.endswith('.' + d) for d in ALLOWED_CALLBACK_DOMAINS)


class GitHubLogin(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [_OAuthThrottle]

    def post(self, request, *args, **kwargs):
        code = request.data.get('code')
        state = request.data.get('state')
        if not code:
            return Response({"error": "Code not provided"}, status=status.HTTP_400_BAD_REQUEST)

        # --- 【Sprint 1 安全加固】OAuth state CSRF 校验 ---
        # 前端必须先把后端 /oauth/github/state/ 拿到的 state 传回来比对。
        expected_state = request.session.get(OAUTH_STATE_SESSION_KEY)
        if not expected_state or not state or not secrets.compare_digest(str(expected_state), str(state)):
            logger.warning("OAuth state 校验失败: user=%s", request.user if request.user.is_authenticated else 'anon')
            return Response({"error": "Invalid OAuth state"}, status=status.HTTP_400_BAD_REQUEST)
        # 一次性使用，立即清掉（防重放）
        try:
            del request.session[OAUTH_STATE_SESSION_KEY]
        except KeyError:
            pass
        # -----------------------------------------------

        logger.info("GitHubLogin: start")

        adapter = GitHubOAuth2Adapter(request)
        provider = adapter.get_provider()

        # 回调地址白名单校验（env 失陷时拦截）
        default_callback = "http://localhost:5173/oauth/callback"
        callback_url = os.getenv("GITHUB_CALLBACK_URL", default_callback)
        if not _is_callback_allowed(callback_url):
            logger.error("GITHUB_CALLBACK_URL 未在白名单: %s", callback_url)
            return Response({"error": "OAuth callback misconfigured"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        client = OAuth2Client(
            request, provider.app.client_id, provider.app.secret,
            adapter.access_token_method, adapter.access_token_url,
            callback_url, provider.get_scope(),
        )

        try:
            access_token_data = client.get_access_token(code)
            if 'error' in access_token_data:
                return Response({"error": f"GitHub Error: {access_token_data.get('error_description')}"},
                                status=status.HTTP_400_BAD_REQUEST)

            access_token = access_token_data['access_token']
            social_token = SocialToken(app=provider.app, token=access_token)

            login = adapter.complete_login(request, provider.app, social_token)

            github_uid = login.account.extra_data.get('id')
            username = login.account.extra_data.get('login')
            email = login.account.extra_data.get('email')

            # 不再 print 用户名/邮箱，只记脱敏日志
            logger.info("GitHubLogin: uid=%s username=%s has_email=%s", github_uid, username, bool(email))

            if not email:
                logger.info("GitHubLogin: email hidden, fetching private emails")
                try:
                    email_resp = requests.get(
                        "https://api.github.com/user/emails",
                        headers={"Authorization": f"token {access_token}"}
                    )
                    if email_resp.status_code == 200:
                        emails = email_resp.json()
                        for e in emails:
                            if e.get('primary') and e.get('verified'):
                                email = e.get('email')
                                break
                        if not email:
                            for e in emails:
                                if e.get('verified'):
                                    email = e.get('email')
                                    break
                except Exception as e:
                    logger.exception("GitHubLogin: failed to fetch private email: %s", e)

            if not email:
                return Response({'error': '无法从您的 GitHub 账户获取有效的邮箱地址，请检查 GitHub 设置。'},
                                status=status.HTTP_400_BAD_REQUEST)

            # 查找或创建用户逻辑
            try:
                social_account = SocialAccount.objects.get(provider='github', uid=github_uid)
                user = social_account.user
            except SocialAccount.DoesNotExist:
                # 仅当用户**显式确认**时（session 中存在 oauth_link_confirmed 标志）才允许按邮箱自动绑定
                # 默认不再"按邮箱静默接管"。
                link_confirmed = request.session.pop('oauth_link_confirmed', False)
                try:
                    user = User.objects.get(email__iexact=email)
                    if not link_confirmed:
                        logger.warning("GitHubLogin: 邮箱 %s 命中已有用户，但未确认，阻止静默接管。", email)
                        # Sprint 5: 额外写一个 sentinel 状态 + 跳转 URL，让前端可以做二次确认弹窗
                        # （前端拿到 oauth_link_required 后跳到 /oauth/link-confirm 并重发）
                        return Response(
                            {
                                "error": "该邮箱已注册，请先登录后到'账号绑定'页面手动绑定 GitHub。",
                                "code": "oauth_link_required",
                                "login_url": "/login?redirect=/dashboard/profile",
                            },
                            status=status.HTTP_409_CONFLICT,
                        )
                except User.DoesNotExist:
                    if User.objects.filter(username__iexact=username).exists():
                        username = f"{username}_{github_uid}"
                    user = User.objects.create_user(username=username, email=email)

                SocialAccount.objects.create(
                    user=user,
                    provider='github',
                    uid=github_uid,
                    extra_data=login.account.extra_data
                )

            refresh = RefreshToken.for_user(user)
            return Response({
                'access': str(refresh.access_token),
                'refresh': str(refresh)
            }, status=status.HTTP_200_OK)

        except HTTPError:
            logger.exception("GitHubLogin: HTTPError")
            return Response({"error": "与 GitHub 通信失败"}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.exception("GitHubLogin: 意外错误")
            return Response({"error": f"发生意外错误: {e}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class GitHubStateView(APIView):
    """前端进入登录页时先调一次拿 state，并把 state 存到 session。
    前端调 /github/login/ 时必须把这个 state 回传，否则后端拒绝。"""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [_OAuthThrottle]

    def get(self, request, *args, **kwargs):
        state = secrets.token_urlsafe(32)
        request.session[OAUTH_STATE_SESSION_KEY] = state
        return Response({"state": state}, status=status.HTTP_200_OK)


class GitHubLinkConfirmView(APIView):
    """Sprint 5: 已登录用户在二次确认后调用本接口，会在 session 中留下 'oauth_link_confirmed' 标记。
    前端随后重定向到 GitHub OAuth 链接 → 回调 /github/ 时，邮箱冲突会被允许接管。"""
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [_OAuthThrottle]

    def post(self, request, *args, **kwargs):
        # 仅标记本次会话；不立即做副作用
        request.session['oauth_link_confirmed'] = True
        return Response({"message": "已确认，下一步请重新发起 GitHub 授权。"}, status=status.HTTP_200_OK)


class GitHubConnect(APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [_OAuthThrottle]

    def post(self, request, *args, **kwargs):
        code = request.data.get('code')
        state = request.data.get('state')
        if not code:
            return Response({"error": "Code not provided"}, status=status.HTTP_400_BAD_REQUEST)

        # 连接流程同样需要 state
        expected_state = request.session.get(OAUTH_STATE_SESSION_KEY)
        if not expected_state or not state or not secrets.compare_digest(str(expected_state), str(state)):
            logger.warning("GitHubConnect state 校验失败: user=%s", request.user.id)
            return Response({"error": "Invalid OAuth state"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            del request.session[OAUTH_STATE_SESSION_KEY]
        except KeyError:
            pass

        adapter = GitHubOAuth2Adapter(request)
        provider = adapter.get_provider()

        default_callback = "http://localhost:5173/oauth/callback"
        callback_url = os.getenv("GITHUB_CALLBACK_URL", default_callback)
        if not _is_callback_allowed(callback_url):
            logger.error("GITHUB_CALLBACK_URL 未在白名单: %s", callback_url)
            return Response({"error": "OAuth callback misconfigured"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        client = OAuth2Client(
            request, provider.app.client_id, provider.app.secret,
            adapter.access_token_method, adapter.access_token_url,
            callback_url, provider.get_scope(),
        )

        try:
            access_token_data = client.get_access_token(code)
            if 'error' in access_token_data:
                return Response({"error": f"GitHub Error: {access_token_data.get('error_description')}"},
                                status=status.HTTP_400_BAD_REQUEST)

            access_token = access_token_data['access_token']
            social_token = SocialToken(app=provider.app, token=access_token)
            login = adapter.complete_login(request, provider.app, social_token)

            if SocialAccount.objects.filter(provider='github', uid=login.account.uid).exists():
                return Response({"error": "此 GitHub 账户已被其他用户绑定。"}, status=status.HTTP_400_BAD_REQUEST)

            login.connect(request, request.user)
            return Response({"message": "GitHub 账户成功绑定！"}, status=status.HTTP_200_OK)

        except Exception as e:
            logger.exception("GitHubConnect: 意外错误")
            return Response({"error": f"发生意外错误: {e}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
