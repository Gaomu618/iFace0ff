from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth import get_user_model

User = get_user_model()


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    """
    Sprint 1 安全加固：
    - 移除 pre_social_login 中的"按邮箱静默接管"逻辑。
    - 邮箱冲突时的关联决策完全交给 view_oauth 处理，并在 session 中要求显式确认标记。
    - 这样可以避免 OAuth Login CSRF（攻击者用其 GitHub 邮箱匹配受害者本地账户）。
    """

    def pre_social_login(self, request, sociallogin):
        """
        仅做最轻的处理：保留 allauth 默认行为，**不再自动 connect 已有用户**。
        业务侧的关联策略（邮箱冲突时是拒绝、要求二次确认、还是直接接管）由 views_oauth.py 决定。
        """
        return None

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        return user
