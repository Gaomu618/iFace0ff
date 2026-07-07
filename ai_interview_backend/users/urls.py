from django.urls import path, include
from .views_auth import (
    UserRegisterView,
    SendCodeView,
    AvatarUploadView,
    UserProfileView,
    PasswordChangeView,
    SocialAccountDisconnectView,
    TokenRefreshCookieView,
    LogoutView,
    WsTokenView,
    CookieLoginView,
)
from .views_oauth import GitHubLogin, GitHubConnect, GitHubStateView, GitHubLinkConfirmView

urlpatterns = [
    # --- 常规认证与用户管理 ---
    # Sprint 5: 替换 simplejwt 的默认 TokenObtainPairView — 后者只返回 body，不会写 httpOnly cookie。
    path('login/', CookieLoginView.as_view(), name='auth-login-cookie'),
    path('register/', UserRegisterView.as_view(), name='user-register'),
    path('send-code/', SendCodeView.as_view(), name='send-code'),
    path('upload-avatar/', AvatarUploadView.as_view(), name='upload-avatar'),
    path('profile/', UserProfileView.as_view(), name='user-profile'),
    path('password/change/', PasswordChangeView.as_view(), name='password-change'),
    # Sprint 1: httpOnly cookie refresh / logout / ws token
    path('token/refresh/', TokenRefreshCookieView.as_view(), name='token-refresh-cookie'),
    path('logout/', LogoutView.as_view(), name='logout'),
    path('ws-token/', WsTokenView.as_view(), name='ws-token'),

    # --- 第三方 OAuth ---
    # 前端先 GET /github/state/ 拿 state，再把 state 随 code 一起 POST 到 /github/。
    path('github/state/', GitHubStateView.as_view(), name='github_state'),
    path('github/', GitHubLogin.as_view(), name='github_login'),
    path('github/connect/', GitHubConnect.as_view(), name='github_connect'),
    path('github/link-confirm/', GitHubLinkConfirmView.as_view(), name='github_link_confirm'),
    # 【核心修正】使用我们自己的解绑 API
    # URL 格式: /api/v1/auth/social/disconnect/{account_id}/
    path('social/disconnect/<int:account_id>/', SocialAccountDisconnectView.as_view(), name='social-disconnect'),

    # --- dj-rest-auth 内部依赖 ---
    path('registration/', include('dj_rest_auth.registration.urls'))
]