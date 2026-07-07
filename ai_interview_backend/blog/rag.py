# ai-interview-backend/blog/rag.py
"""
博客 RAG（向量检索）模块。

升级时间：2026-06
- 替代旧的 tag/category 启发式匹配 (blog/recommendations.py)
- 向量库：ChromaDB (HTTP 客户端模式，部署为 docker 容器或 chroma run 进程)
- Embedding：sklearn TF-IDF + jieba 中文分词
  （之所以没用 fastembed：环境 SSL 不能下载 HuggingFace 上的 ONNX 模型；
   sklearn + jieba 零网络依赖，中文支持稳定，调用方接口与 fastembed 版完全一致）

公开 API：
- embed_post(post)              单篇文章向量化入 Chroma
- embed_posts_bulk(post_ids)    批量向量化（回填用）
- delete_post_embedding(post_id) 从 Chroma 中删除
- recommend_posts(post_id, top_n)  返回 top_n 推荐文章 id 列表
- recommend_posts_for_query(text, top_n)  按纯文本查询推荐（未来扩展）
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Iterable

import chromadb
from chromadb.config import Settings
from django.conf import settings
import jieba
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .models import Post

logger = logging.getLogger(__name__)

CHROMA_COLLECTION_NAME = "blog_posts"
_MAX_TEXT_CHARS = 1800

# 全局 TF-IDF 向量器（单例）。随 Chroma 中的 documents 动态重建。
_vectorizer: TfidfVectorizer | None = None
_vectorizer_lock = threading.Lock()


# ---------------------------------------------------------------------------
# 单例：Chroma 客户端
# ---------------------------------------------------------------------------
_chroma_client: chromadb.HttpClient | None = None
# Sprint 5: 健康状态 — 第一次连接失败后短路 60s，避免每次 Post 保存都重连导致阻塞
_chroma_last_failed_at: float | None = None
_CHROMA_BACKOFF_SECONDS = 60


def _is_chroma_in_backoff() -> bool:
    if _chroma_last_failed_at is None:
        return False
    import time
    return (time.time() - _chroma_last_failed_at) < _CHROMA_BACKOFF_SECONDS


def _get_chroma_client() -> chromadb.HttpClient:
    global _chroma_client, _chroma_last_failed_at
    if _chroma_client is None:
        if _is_chroma_in_backoff():
            raise ConnectionError(f"ChromaDB 在 backoff 中（{_CHROMA_BACKOFF_SECONDS}s）")
        host = getattr(settings, "CHROMA_HOST", os.getenv("CHROMA_HOST", "localhost"))
        port = int(getattr(settings, "CHROMA_PORT", os.getenv("CHROMA_PORT", "8000")))
        logger.info("[RAG] 连接 Chroma @ %s:%s", host, port)
        _chroma_client = chromadb.HttpClient(
            host=host,
            port=port,
            settings=Settings(anonymized_telemetry=False),
        )
    return _chroma_client


def _get_collection():
    try:
        client = _get_chroma_client()
        return client.get_or_create_collection(
            name=CHROMA_COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
    except Exception as exc:
        # 任何连接失败都进入 backoff 状态
        global _chroma_last_failed_at
        import time
        _chroma_last_failed_at = time.time()
        _chroma_client = None
        logger.warning("[RAG] Chroma 连接失败，进入 %ss backoff: %s", _CHROMA_BACKOFF_SECONDS, exc)
        raise


# ---------------------------------------------------------------------------
# 中文分词 + TF-IDF 向量化
# ---------------------------------------------------------------------------
def _tokenize_zh(text: str) -> list[str]:
    """jieba 分词，去标点、去单字。"""
    if not text:
        return []
    # jieba.cut 返回 generator；过滤掉纯空白与单字（噪音大）
    return [w for w in jieba.cut(text) if w.strip() and len(w) > 1]


def _vectorizer_new() -> TfidfVectorizer:
    return TfidfVectorizer(
        tokenizer=_tokenize_zh,
        token_pattern=None,  # 显式禁用（与 tokenizer 互斥）
        max_features=20000,
        ngram_range=(1, 2),
        min_df=1,
        sublinear_tf=True,
    )


def _ensure_vectorizer(corpus: list[str]) -> TfidfVectorizer:
    """
    拿到 corpus 后懒初始化 vectorizer。
    corpus 必须非空；调用方先做空判断。
    """
    global _vectorizer
    with _vectorizer_lock:
        if _vectorizer is None:
            _vectorizer = _vectorizer_new()
            _vectorizer.fit(corpus)
        return _vectorizer


# ---------------------------------------------------------------------------
# 文本拼装
# ---------------------------------------------------------------------------
def _build_document(post: Post) -> str:
    """把 Post 拼成一段适合 embedding 的纯文本。"""
    parts = [post.title.strip()]
    if post.excerpt:
        parts.append(post.excerpt.strip())
    parts.append(post.content or "")
    text = "\n\n".join(p for p in parts if p)
    if len(text) > _MAX_TEXT_CHARS:
        text = text[:_MAX_TEXT_CHARS]
    return text


def _post_metadata(post: Post) -> dict:
    return {
        "category_id": post.category_id or -1,
        "status": post.status,
        "view_count": int(post.view_count),
        "is_featured": bool(post.is_featured),
        "published_at_ts": int(post.published_at.timestamp()) if post.published_at else 0,
        "tag_ids": ",".join(str(t.id) for t in post.tags.all()),
    }


# ---------------------------------------------------------------------------
# 公开 API：embed
# ---------------------------------------------------------------------------
def _embed_text(text: str) -> list[float]:
    """用 TF-IDF 把单条文本转成稠密向量（与 Chroma 期望的 float list 兼容）。"""
    coll = _get_collection()
    res = coll.get(include=["documents"])
    corpus = res.get("documents") or []
    valid = [d for d in corpus if d]
    if not valid:
        # collection 还没任何文档 → 先把当前 text 单独 fit，得到一个临时 vocab
        vec = _vectorizer_new()
        dense = vec.fit_transform([text]).toarray()[0]
    else:
        all_docs = valid + [text]
        vec = _ensure_vectorizer(all_docs)
        dense = vec.transform([text]).toarray()[0]
    return dense.astype(float).tolist()


def embed_post(post: Post) -> None:
    """单篇文章 embedding 入库。已发布状态时调用。"""
    if post.status != "published":
        return
    try:
        collection = _get_collection()
        document = _build_document(post)
        if not document.strip():
            logger.warning("[RAG] Post %s 文档为空，跳过 embedding", post.id)
            return
        embedding = _embed_text(document)
        collection.upsert(
            ids=[str(post.id)],
            embeddings=[embedding],
            metadatas=[_post_metadata(post)],
            documents=[document],
        )
        logger.info("[RAG] Post %s embedding 已写入", post.id)
    except Exception as exc:
        logger.exception("[RAG] Post %s embedding 失败: %s", post.id, exc)
        raise


def embed_posts_bulk(post_ids: Iterable[int]) -> int:
    """批量 embedding（一次性 backfill 用）。返回成功数。"""
    ok = 0
    for pid in post_ids:
        try:
            post = Post.objects.get(id=pid, status="published")
        except Post.DoesNotExist:
            continue
        try:
            embed_post(post)
            ok += 1
        except Exception:
            continue
    return ok


def delete_post_embedding(post_id: int) -> None:
    try:
        collection = _get_collection()
        collection.delete(ids=[str(post_id)])
        logger.info("[RAG] Post %s embedding 已删除", post_id)
    except Exception as exc:
        logger.exception("[RAG] Post %s embedding 删除失败: %s", post_id, exc)


# ---------------------------------------------------------------------------
# 公开 API：检索
# ---------------------------------------------------------------------------
def _popular_fallback(post_id: int, top_n: int) -> list[int]:
    """Chroma 不可用时的兜底：按 view_count 返回热门 published 文章。"""
    qs = (
        Post.objects.filter(status="published")
        .exclude(id=post_id)
        .order_by("-view_count")[:top_n]
    )
    return [p.id for p in qs]


def recommend_posts(post_id: int, top_n: int = 5) -> list[int]:
    """对指定 Post 返回 top_n 个最相关的 Post id 列表。"""
    try:
        post = Post.objects.get(id=post_id, status="published")
    except Post.DoesNotExist:
        return []

    try:
        collection = _get_collection()
        document = _build_document(post)
        if not document.strip():
            return _popular_fallback(post_id, top_n)

        query_vec = _embed_text(document)
        result = collection.query(
            query_embeddings=[query_vec],
            n_results=top_n + 1,  # 多取一个以便排除自己
        )
        ids: list[str] = (result.get("ids") or [[]])[0]
        out: list[int] = []
        for sid in ids:
            try:
                pid = int(sid)
            except (TypeError, ValueError):
                continue
            if pid == post_id:
                continue
            out.append(pid)
            if len(out) >= top_n:
                break
        if out:
            return out
        return _popular_fallback(post_id, top_n)
    except Exception as exc:
        logger.exception("[RAG] recommend_posts(%s) Chroma 查询失败，回退热门: %s", post_id, exc)
        return _popular_fallback(post_id, top_n)


def recommend_posts_for_query(text: str, top_n: int = 5, category_id: int | None = None) -> list[int]:
    """
    按纯文本查询返回相关 Post id 列表（用于未来 "搜博客" 功能）。
    category_id 不为空时加 where 过滤。
    """
    try:
        collection = _get_collection()
        query_vec = _embed_text(text)
        where = {"category_id": category_id} if category_id is not None else None
        result = collection.query(
            query_embeddings=[query_vec],
            n_results=top_n,
            where=where,
        )
        ids = (result.get("ids") or [[]])[0]
        return [int(sid) for sid in ids if str(sid).isdigit()]
    except Exception as exc:
        logger.exception("[RAG] recommend_posts_for_query 失败: %s", exc)
        return []