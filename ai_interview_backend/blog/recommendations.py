# ai-interview-backend/blog/recommendations.py
"""
⚠️ DEPRECATED — 2026-06 全栈升级后停用。

旧的 tag/category 启发式匹配逻辑保留为 backward-compat shim，仅在
外部脚本意外 import 时给一个清晰的弃用提示。新代码请改用 `blog.rag`。

实际推荐入口已迁移到：
    blog.rag.recommend_posts(post_id, top_n)
    blog.rag.recommend_posts_for_query(text, top_n, category_id)
"""

import warnings

warnings.warn(
    "blog.recommendations 已弃用，请改用 blog.rag.recommend_posts",
    DeprecationWarning,
    stacklevel=2,
)


def calculate_recommendations(post, top_n: int = 5) -> list[int]:
    """占位实现：新代码必须改用 blog.rag.recommend_posts。"""
    from .rag import recommend_posts
    warnings.warn(
        "calculate_recommendations 已迁移到 blog.rag.recommend_posts，请更新调用点。",
        DeprecationWarning,
        stacklevel=2,
    )
    return recommend_posts(post.id, top_n=top_n)