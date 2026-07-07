# ai_interview_backend/users/upload_validators.py
# Sprint 3 安全加固：集中所有用户上传文件的 MIME/扩展名/大小/Magic-bytes 校验。
# 防止 .html/.svg/.js 等被存到 MEDIA_ROOT 然后用 MEDIA_URL 当 HTML 渲染造成的存储型 XSS。

import os
import struct
from typing import Iterable, Optional

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _


# ---------------------------------------------------------------------------
# 配置：每种资源类型有独立的允许集
# ---------------------------------------------------------------------------

AVATAR_ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
AVATAR_ALLOWED_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
AVATAR_MAGIC_CHECK = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (b"RIFF",),  # 进一步需要 WEBP 在第 8 字节
}
AVATAR_MAX_BYTES = 2 * 1024 * 1024

RESUME_ALLOWED_EXTS = {".pdf", ".docx", ".doc", ".txt", ".md"}
RESUME_ALLOWED_MIMES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/plain",
    "text/markdown",
}
RESUME_MAGIC_CHECK = {
    "application/pdf": (b"%PDF-",),
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": (b"PK\x03\x04",),
    "application/msword": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
}
RESUME_MAX_BYTES = 10 * 1024 * 1024

BLOG_COVER_ALLOWED_EXTS = AVATAR_ALLOWED_EXTS
BLOG_COVER_ALLOWED_MIMES = AVATAR_ALLOWED_MIMES
BLOG_COVER_MAGIC_CHECK = AVATAR_MAGIC_CHECK
BLOG_COVER_MAX_BYTES = 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# 校验工具
# ---------------------------------------------------------------------------

def _ext(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


def _detect_kind_from_magic(head: bytes, content_type: str) -> Optional[str]:
    """基于文件头部 magic bytes 推测真实类型。
    返回标准化 mime，如果匹配不到返回 None（表示未知，应拒收）。"""
    for mime, signatures in AVATAR_MAGIC_CHECK.items():
        for sig in signatures:
            if head.startswith(sig):
                if mime == "image/webp":
                    # RIFF....WEBP
                    if len(head) >= 12 and head[8:12] == b"WEBP":
                        return mime
                    continue
                return mime
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"PK\x03\x04"):
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "application/msword"
    return None


def validate_upload(file_obj, *,
                    allowed_exts: Iterable[str],
                    allowed_mimes: Iterable[str],
                    magic_check: Optional[dict] = None,
                    max_bytes: int,
                    label: str = "file"):
    """
    通用上传校验。
    校验项：扩展名、MIME（前端声明 + 后端 magic bytes）、大小。
    """
    if file_obj is None:
        raise ValidationError({label: _("没有提供文件")})

    ext = _ext(file_obj.name)
    if ext not in allowed_exts:
        raise ValidationError({label: _(f"不支持的文件扩展名: {ext}")})

    if file_obj.size is not None and file_obj.size > max_bytes:
        mb = max_bytes / 1024 / 1024
        raise ValidationError({label: _(f"文件超过 {mb:.0f}MB 限制")})

    declared_mime = (getattr(file_obj, "content_type", "") or "").lower()
    if declared_mime and declared_mime not in allowed_mimes:
        # 仅当有声明时才拒；某些客户端不送 content_type，靠 magic 验
        raise ValidationError({label: _(f"不支持的 MIME 类型: {declared_mime}")})

    # Magic-bytes 验证（至少读取 12 字节）
    try:
        head = file_obj.read(16)
    except Exception as e:
        raise ValidationError({label: _(f"无法读取文件: {e}")})
    finally:
        try:
            file_obj.seek(0)
        except Exception:
            pass

    detected = _detect_kind_from_magic(head, declared_mime)
    if detected is None:
        raise ValidationError({label: _("文件内容与扩展名不匹配，禁止上传。")})

    if magic_check is not None:
        # 进一步校验：detected 是否在期望列表里
        if not any(head.startswith(sig) for sig in magic_check.get(detected, ())):
            raise ValidationError({label: _("文件 magic-bytes 校验失败。")})

    if declared_mime and detected and declared_mime != detected:
        # 声明是 jpg 但实际是 png，放行但记录；声明是 html 但实际是 jpg，应在前面已拒绝
        pass


def validate_avatar(file_obj):
    return validate_upload(
        file_obj,
        allowed_exts=AVATAR_ALLOWED_EXTS,
        allowed_mimes=AVATAR_ALLOWED_MIMES,
        magic_check=AVATAR_MAGIC_CHECK,
        max_bytes=AVATAR_MAX_BYTES,
        label="avatar",
    )


def validate_resume_file(file_obj):
    return validate_upload(
        file_obj,
        allowed_exts=RESUME_ALLOWED_EXTS,
        allowed_mimes=RESUME_ALLOWED_MIMES,
        magic_check=RESUME_MAGIC_CHECK,
        max_bytes=RESUME_MAX_BYTES,
        label="resume",
    )


def validate_blog_cover(file_obj):
    return validate_upload(
        file_obj,
        allowed_exts=BLOG_COVER_ALLOWED_EXTS,
        allowed_mimes=BLOG_COVER_ALLOWED_MIMES,
        magic_check=BLOG_COVER_MAGIC_CHECK,
        max_bytes=BLOG_COVER_MAX_BYTES,
        label="cover",
    )