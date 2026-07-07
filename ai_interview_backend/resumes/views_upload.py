# ai_interview_backend/resumes/views_upload.py
import logging
import os
import uuid

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from django.core.files.storage import FileSystemStorage

logger = logging.getLogger(__name__)


class FileUploadView(APIView):
    """
    通用文件上传端点（Sprint 3 安全加固）。

    历史问题：dir 客户端可控 + 扩展名透传 → 攻击者可以上传 .html 到 avatars/，
    借 MEDIA_URL 跨域触发 XSS。

    现在的限制：
    - dir 强制白名单：uploads/avatars/resumes/blog_covers
    - 扩展名强校验：每个目录独立的 allow-list
    - MIME 校验由调用方传入的 content-type 决定，不一致直接拒
    - 100 MB 硬上限（防 DoS）
    """
    permission_classes = [permissions.IsAuthenticated]

    ALLOWED_DIRS = {
        "uploads": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
        "avatars": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
        "resumes": {".pdf", ".docx", ".doc", ".txt", ".md"},
        "blog_covers": {".png", ".jpg", ".jpeg", ".webp", ".gif"},
    }
    DIR_TO_MIMES = {
        "uploads": {"image/jpeg", "image/png", "image/webp", "image/gif",
                    "application/pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "text/plain", "text/markdown"},
        "avatars": {"image/jpeg", "image/png", "image/webp", "image/gif"},
        "resumes": {"application/pdf",
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "application/msword", "text/plain", "text/markdown"},
        "blog_covers": {"image/jpeg", "image/png", "image/webp", "image/gif"},
    }
    MAX_BYTES = 100 * 1024 * 1024

    def post(self, request, *args, **kwargs):
        file_obj = request.FILES.get('file')
        upload_dir = (request.data.get('dir') or 'uploads').strip()

        if not file_obj:
            return Response({'error': '没有提供文件'}, status=status.HTTP_400_BAD_REQUEST)

        if upload_dir not in self.ALLOWED_DIRS:
            return Response({'error': f'不支持的上传目录: {upload_dir}'}, status=status.HTTP_400_BAD_REQUEST)

        ext = os.path.splitext(file_obj.name or "")[1].lower()
        allowed_exts = self.ALLOWED_DIRS[upload_dir]
        if ext not in allowed_exts:
            return Response({'error': f'目录 {upload_dir} 不允许扩展名 {ext}；允许 {sorted(allowed_exts)}'},
                            status=status.HTTP_400_BAD_REQUEST)

        if file_obj.size and file_obj.size > self.MAX_BYTES:
            return Response({'error': f'文件超过 {self.MAX_BYTES // (1024*1024)} MB 限制'},
                            status=status.HTTP_400_BAD_REQUEST)

        ctype = (getattr(file_obj, "content_type", "") or "").lower()
        allowed_mimes = self.DIR_TO_MIMES[upload_dir]
        if ctype and ctype not in allowed_mimes:
            return Response({'error': f'目录 {upload_dir} 不允许 MIME {ctype}'},
                            status=status.HTTP_400_BAD_REQUEST)

        # 文件名强制 UUID 前缀，根除"原始文件名 + 扩展名"导致的脚本文件落地
        unique_filename = f"{uuid.uuid4().hex}{ext}"

        # 路径归一化：禁止任何 ../
        save_path = os.path.normpath(os.path.join(upload_dir, unique_filename))
        if save_path.startswith("..") or os.path.isabs(save_path):
            return Response({'error': '非法上传路径'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            fs = FileSystemStorage()
            filename = fs.save(save_path, file_obj)
            file_url = fs.url(filename)
        except Exception as e:
            logger.exception("FileUploadView save failed")
            return Response({'error': f'文件保存失败: {e}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response({
            'message': '文件上传成功',
            'file_url': file_url,
        }, status=status.HTTP_201_CREATED)