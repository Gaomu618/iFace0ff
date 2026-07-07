# Generated for 2026-06 全栈升级

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('system', '0004_aimodel_supports_json_mode'),
    ]

    operations = [
        migrations.AddField(
            model_name='aimodel',
            name='is_default',
            field=models.BooleanField(db_index=True, default=False, verbose_name='系统默认模型'),
        ),
    ]