# users/models.py
from django.db import models
from django.contrib.auth.models import AbstractUser


class SoftDeleteQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(is_deleted=False)

    def dead(self):
        return self.filter(is_deleted=True)


class SoftDeleteManager(models.Manager):
    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(is_deleted=False)

    # Sprint 5 修复：Django 的 authenticate() 会调 get_by_natural_key，
    # 自定义 Manager 不继承基类 Manager 的同名方法时 login 报 500。
    # 这里直接查表绕开软删过滤（认证必须能查到被软删账户以正确返回 None）。
    def get_by_natural_key(self, username):
        # 用 raw SQL 走默认表，避免触发 AllObjectsManager 的递归
        return self.model._base_manager.get(**{self.model.USERNAME_FIELD: username})


class AllObjectsManager(models.Manager):
    """绕过软删除过滤，用于管理后台 / 审计 / 数据迁移。"""
    pass


class User(AbstractUser):
    """
    自定义用户模型（Sprint 2: 已支持软删除）
    - `is_deleted=True` 时不再出现在常规查询中，但 DB 行保留，
      外键 CASCADE 不会被触发（delete() 内部不走真删）。
    - 想硬删除时调用 `user.hard_delete()`。
    """
    class Role(models.TextChoices):
        CANDIDATE = 'candidate', '求职者'
        HR = 'hr', '企业HR'
        ADMIN = 'admin', '管理员'

    class Status(models.IntegerChoices):
        DISABLED = 0, '禁用'
        NORMAL = 1, '正常'

    first_name = None
    last_name = None

    email = models.EmailField(unique=True, verbose_name='邮箱')

    phone = models.CharField(max_length=20, unique=True, null=True, blank=True, verbose_name='手机号')
    avatar = models.ImageField(upload_to='avatars/', null=True, blank=True, verbose_name='头像')
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CANDIDATE, verbose_name='角色')
    status = models.IntegerField(choices=Status.choices, default=Status.NORMAL, verbose_name='状态')

    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    # --- Sprint 2 软删除字段 ---
    is_deleted = models.BooleanField(default=False, db_index=True, verbose_name='是否已软删')
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name='软删时间')

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    # 默认 Manager 过滤掉已软删；后台 / 审计用 all_objects 拿全集
    objects = SoftDeleteManager()
    all_objects = AllObjectsManager()

    def __str__(self):
        return self.email

    def delete(self, using=None, keep_parents=False):
        """
        Sprint 2 重写：把真删换成软删，避免 CASCADE 链式摧毁用户的简历/面试/报告。
        """
        from django.utils import timezone
        if self.is_deleted:
            return (0, {})
        self.is_deleted = True
        self.deleted_at = timezone.now()
        # 软删时把账号置为 inactive，阻止登录
        self.is_active = False
        self.save(update_fields=['is_deleted', 'deleted_at', 'is_active', 'updated_at'])
        return (1, {self._meta.label: 1})

    def hard_delete(self, using=None, keep_parents=False):
        """真删。仅供管理员脚本使用，会触发 CASCADE。"""
        return super().delete(using=using, keep_parents=keep_parents)

    def restore(self):
        """恢复软删用户。"""
        if not self.is_deleted:
            return
        self.is_deleted = False
        self.deleted_at = None
        self.is_active = True
        self.save(update_fields=['is_deleted', 'deleted_at', 'is_active', 'updated_at'])
