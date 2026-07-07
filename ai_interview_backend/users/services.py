# users/services.py
import logging
import secrets
from django.core.mail import send_mail
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)


def generate_email_code() -> str:
    """生成一个6位的随机数字验证码（使用密码学安全 RNG）。"""
    return f"{secrets.randbelow(1_000_000):06d}"


# 限流配置：每个邮箱 1 分钟最多 1 次、1 小时最多 5 次、24 小时最多 15 次；
# 每个 IP 1 小时最多 10 次、24 小时最多 30 次。
EMAIL_CODE_THROTTLE = {
    "per_email_minute": 1,
    "per_email_hour": 5,
    "per_email_day": 15,
    "per_ip_hour": 10,
    "per_ip_day": 30,
    "code_ttl_seconds": 300,
}


def _is_throttled(scope: str, key: str, limit: int, window_seconds: int) -> bool:
    """通用滑动窗口限流（按计数 + 过期时间）。"""
    cache_key = f"throttle:{scope}:{key}"
    try:
        count = cache.incr(cache_key)
    except ValueError:
        # key 不存在，初始化为 1 并设置过期时间
        cache.set(cache_key, 1, timeout=window_seconds)
        return False
    return count > limit


def check_email_throttle(email: str, ip: str) -> tuple[bool, str]:
    """检查邮箱/IP 是否被限流。返回 (是否超限, 错误信息)。"""
    # 邮箱维度
    if _is_throttled("email_min", email, EMAIL_CODE_THROTTLE["per_email_minute"], 60):
        return True, "请求过于频繁，请 1 分钟后再试。"
    if _is_throttled("email_hour", email, EMAIL_CODE_THROTTLE["per_email_hour"], 3600):
        return True, "该邮箱 1 小时内请求次数过多，请稍后再试。"
    if _is_throttled("email_day", email, EMAIL_CODE_THROTTLE["per_email_day"], 86400):
        return True, "该邮箱 24 小时内请求次数过多，请明天再试。"
    # IP 维度
    if ip:
        if _is_throttled("ip_hour", ip, EMAIL_CODE_THROTTLE["per_ip_hour"], 3600):
            return True, "当前 IP 1 小时内请求次数过多，请稍后再试。"
        if _is_throttled("ip_day", ip, EMAIL_CODE_THROTTLE["per_ip_day"], 86400):
            return True, "当前 IP 24 小时内请求次数过多，请明天再试。"
    return False, ""


def send_verification_code(email: str, ip: str = "") -> bool:
    """
    生成验证码，存入Redis，并发送邮件。
    入口处调用 check_email_throttle 防止邮箱轰炸。
    """
    throttled, msg = check_email_throttle(email, ip or "unknown")
    if throttled:
        logger.warning("邮箱验证码限流命中: email=%s ip=%s reason=%s", email, ip, msg)
        # 仍返回 True 视作"成功"，由视图层负责把 msg 返回给客户端。
        # 这里改用 raise 让上层能精确控制 HTTP 状态码。
        raise ValueError(msg)

    code = generate_email_code()
    cache_key = f"email_code_{email}"
    cache.set(cache_key, code, timeout=EMAIL_CODE_THROTTLE["code_ttl_seconds"])

    subject = '【IFaceOff】您的注册验证码'
    message = (
        '您好！\n\n'
        f'您的注册验证码是：{code}\n\n'
        f'该验证码{EMAIL_CODE_THROTTLE["code_ttl_seconds"] // 60}分钟内有效，请勿泄露给他人。\n\n'
        '感谢您使用 IFaceOff 智能面试平台！'
    )

    try:
        send_mail(
            subject,
            message,
            settings.DEFAULT_FROM_EMAIL,
            [email],
            fail_silently=False,
        )
        # 注意：不再打印验证码本身，只记录"已发送"事件，避免日志泄露。
        logger.info("验证码邮件已发送: email=%s", email)
        return True
    except Exception as e:
        logger.exception("发送验证码邮件失败: email=%s", email)
        return False
