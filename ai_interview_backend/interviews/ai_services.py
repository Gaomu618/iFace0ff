# ai-interview-backend/interviews/ai_services.py
"""
LLM 调用层。

升级要点（2026-06）：
- 默认模型从 MiniMax-Text-01 → MiniMax-M3，可由环境变量 MINIMAX_MODEL 覆盖；
- AIModel 新增 is_default 字段，全局唯一默认模型在 admin 切换，无需发版；
- _call_openai_api 支持 json_schema 严格模式（OpenAI-compatible 协议），5 个 JSON 调用点切过去；
- 13 处 print(...) 改 logger；
- 客户端调用方签名保持完全向后兼容。
"""

import os
import re
import json
import logging
from typing import Any, Iterator
from openai import OpenAI, BadRequestError
from dotenv import load_dotenv
from users.models import User
from system.models import AISetting, AIModel

load_dotenv()

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Sprint 5: 流式输出清洗 — 剔除 <think>...</think> 等 CoT 泄漏块
# ---------------------------------------------------------------------------
# M3 / DeepSeek-R1 等带思维链的模型会在 stream 输出里夹带
#  <think>...</think>   块，必须在传给前端之前剥离。
#
# 实现：状态机。
# - 收集上游 chunk 累积在 self._buf；
# - 如果在 think 块中：找 </think>；找不到就继续吞；
# - 不在 think 块中：找 <，把 < 之前的内容输出，剩下的继续扫描；
# - 流结束后残余 buffer 若还在 think 中则丢弃，否则输出。
# - 顺手过滤 chatml 控制 token（<|im_start|> 等）。

_THINK_START_RE = re.compile(r"<think\b[^>]*>", re.IGNORECASE)
_THINK_END_RE = re.compile(r"</think\s*>", re.IGNORECASE)
_CHATML_RE = re.compile(r"<\|[a-z_]+\|>", re.IGNORECASE)


def _strip_think_blocks(text: str) -> str:
    """
    同步文本清洗：去掉 <think>...</think> 和 chatml 标签，折叠多余空行。
    用于非流式调用（analyze_answer / generate_final_report 等）。
    """
    if not text:
        return text
    text = _CHATML_RE.sub("", text)
    while True:
        m = _THINK_START_RE.search(text)
        if not m:
            break
        # 找对应结束标签
        end_m = _THINK_END_RE.search(text, m.end())
        if end_m:
            text = text[:m.start()] + text[end_m.end():]
        else:
            # 没有结束标签，截断到开始处
            text = text[:m.start()]
            break
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class ThinkingFilterStream:
    """透明包装 OpenAI 流式输出，自动剔除 think 块 + chatml 控制 token。

    设计要点：
    - 累积分块直到出现 `<think>` / 疑似 chatml token，再吞掉；
    - 没出现特殊 token 时，**整段缓冲 + 一次输出**（而不是一个字一个字吐，避免破坏 token 流式效果）；
    - 在 think 块中则继续累积，直到出现 </think> 才结束。
    """

    def __init__(self, source: Iterator[str]):
        self._source = source
        self._buf = ""
        self._in_think = False
        self._source_exhausted = False

    def __iter__(self):
        return self

    def __next__(self) -> str:
        while True:
            # 已结束 + buf 也吐完 → 真终止
            if self._source_exhausted and not self._buf:
                raise StopIteration

            # 1) 先尝试从 buf 里吐一个 chunk
            chunk = self._drain_visible()
            if chunk:
                return chunk

            # 2) buf 没东西可吐：拉更多上游数据
            try:
                raw = next(self._source)
            except StopIteration:
                self._source_exhausted = True
                # 流结束：残余 buf 直接返回（_drain_visible 已处理过 think 块）
                # 如果 buf 仍非空，再调一次 _drain_visible
                continue

            self._buf += raw

    def _drain_visible(self) -> str:
        """从 buf 中尝试返回一段可见内容。返回 "" 表示还需要更多上游数据。"""
        while True:
            # 0) 立即过滤 buf 开头可能的 chatml token
            if not self._in_think:
                m = _CHATML_RE.match(self._buf)
                if m:
                    self._buf = self._buf[m.end():]
                    continue

            # 1) 在 think 块中：等 </think>
            if self._in_think:
                end_m = _THINK_END_RE.search(self._buf)
                if end_m is None:
                    # 看是否是自闭合 <think/>（罕见但模型可能输出）
                    lower = self._buf.lower()
                    if "</think/>" in lower:
                        idx = lower.index("</think/>")
                        self._buf = self._buf[idx + len("</think/>"):]
                        self._in_think = False
                        continue
                    return ""  # 等更多数据
                self._buf = self._buf[end_m.end():]
                self._in_think = False
                continue

            # 2) 不在 think：先看是否是 <think> 开标签
            start_m = _THINK_START_RE.match(self._buf)
            if start_m:
                self._in_think = True
                self._buf = self._buf[start_m.end():]
                continue

            # 3) 没有 think 标签：找下一个 <，< 之前的全部输出
            lt_idx = self._buf.find("<")
            if lt_idx == -1:
                # 整段 buf 都没有 < — 全部是可见内容
                if not self._buf:
                    return ""
                out = self._buf
                self._buf = ""
                return re.sub(r"\n{3,}", "\n\n", out)

            # 4) 有 <：先输出 < 之前的内容
            if lt_idx > 0:
                out = self._buf[:lt_idx]
                self._buf = self._buf[lt_idx:]
                if out.strip():
                    return re.sub(r"\n{3,}", "\n\n", out)
                # < 之前只有空白，丢弃，继续判断是不是 think
                continue

            # 5) < 在开头：判断是否是 <think>（前面已 match 过），
            # 不是的话保留 < 当可见字符继续输出，避免误杀 HTML/SVG
            out = self._buf[:1]
            self._buf = self._buf[1:]
            return out

# ---------------------------------------------------------------------------
# 默认配置：环境变量 > DB is_default=True 的行 > 代码常量
# ---------------------------------------------------------------------------
SYSTEM_DEFAULT_API_KEY = os.getenv("MINIMAX_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
DEFAULT_MODEL_SLUG = os.getenv("MINIMAX_MODEL", "MiniMax-M3")


# ---------------------------------------------------------------------------
# 中文硬性约束：模型升级到 MiniMax-M3 后，模型不再自动默认中文，
# 且会泄漏 <think>...</think> 的 CoT 思考过程。统一在所有 system_prompt 顶部追加该规则。
# ---------------------------------------------------------------------------
_ZH_RULE = (
    "【硬性约束 - 违反即视为输出错误】\n"
    "1. 必须全程使用简体中文回复；不要出现任何英文单词或英文长句，岗位名/术语可保留原文。\n"
    "2. 不要输出任何思考过程、内部推理、标签或元描述，禁止使用 <think> / </think> "
    "或类似的 reasoning 标签，禁止输出 'The user is ...' / 'I should ...' / 'Let me think ...' 等思考句。\n"
    "3. 直接给出最终面向候选人的回复文本本身，不要任何前缀（如 '好的'、'以下是'）。"
)


# ---------------------------------------------------------------------------
# JSON Schema 常量（OpenAI-compatible 协议的 json_schema 严格模式）
# ---------------------------------------------------------------------------
QUESTION_SCHEMA: dict[str, Any] = {
    "name": "first_question",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "开场面试问题文本"},
        },
        "required": ["question"],
        "additionalProperties": False,
    },
}

POLISHED_HTML_SCHEMA: dict[str, Any] = {
    "name": "polished_html",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "polished_html": {"type": "string", "description": "润色后的 HTML 字符串"},
        },
        "required": ["polished_html"],
        "additionalProperties": False,
    },
}

FINAL_REPORT_SCHEMA: dict[str, Any] = {
    "name": "final_report",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "overall_score": {"type": "integer", "minimum": 0, "maximum": 100, "description": "0-100 综合得分"},
            "ability_scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "score": {"type": "number", "minimum": 0, "maximum": 5},
                    },
                    "required": ["name", "score"],
                    "additionalProperties": False,
                },
            },
            "overall_comment": {"type": "string"},
            "strength_analysis": {"type": "string"},
            "weakness_analysis": {"type": "string"},
            "improvement_suggestions": {"type": "array", "items": {"type": "string"}},
            "keyword_analysis": {
                "type": "object",
                "properties": {
                    "matched_keywords": {"type": "array", "items": {"type": "string"}},
                    "missing_keywords": {"type": "array", "items": {"type": "string"}},
                    "analysis_comment": {"type": "string"},
                },
                "required": ["matched_keywords", "missing_keywords", "analysis_comment"],
                "additionalProperties": False,
            },
            "star_analysis": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "question_sequence": {"type": "integer"},
                        "is_behavioral_question": {"type": "boolean"},
                        "conforms_to_star": {"type": "boolean"},
                        "overall_star_feedback": {"type": "string"},
                        "situation_analysis": {"type": "string"},
                        "task_analysis": {"type": "string"},
                        "action_analysis": {"type": "string"},
                        "result_analysis": {"type": "string"},
                    },
                    "required": [
                        "question_sequence", "is_behavioral_question", "conforms_to_star",
                        "overall_star_feedback", "situation_analysis", "task_analysis",
                        "action_analysis", "result_analysis",
                    ],
                    "additionalProperties": False,
                },
            },
        },
        "required": [
            "overall_score", "ability_scores", "overall_comment",
            "strength_analysis", "weakness_analysis", "improvement_suggestions",
            "keyword_analysis", "star_analysis",
        ],
        "additionalProperties": False,
    },
}

RESUME_JD_SCHEMA: dict[str, Any] = {
    "name": "resume_jd_analysis",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "overall_score": {"type": "integer", "minimum": 0, "maximum": 100},
            "ability_scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "score": {"type": "number", "minimum": 0, "maximum": 5},
                    },
                    "required": ["name", "score"],
                    "additionalProperties": False,
                },
            },
            "keyword_analysis": {
                "type": "object",
                "properties": {
                    "jd_keywords": {"type": "array", "items": {"type": "string"}},
                    "matched_keywords": {"type": "array", "items": {"type": "string"}},
                    "missing_keywords": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["jd_keywords", "matched_keywords", "missing_keywords"],
                "additionalProperties": False,
            },
            "strengths_analysis": {"type": "array", "items": {"type": "string"}},
            "weaknesses_analysis": {"type": "array", "items": {"type": "string"}},
            "suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "module": {"type": "string"},
                        "suggestion": {"type": "string"},
                    },
                    "required": ["module", "suggestion"],
                    "additionalProperties": False,
                },
            },
        },
        "required": [
            "overall_score", "ability_scores", "keyword_analysis",
            "strengths_analysis", "weaknesses_analysis", "suggestions",
        ],
        "additionalProperties": False,
    },
}

RESUME_GENERATION_SCHEMA: dict[str, Any] = {
    "name": "resume_generation",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "sidebar": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "componentName": {"type": "string"},
                        "moduleType": {"type": "string"},
                        "title": {"type": "string"},
                        "props": {"type": "object"},
                    },
                    "required": ["id", "componentName", "moduleType", "title", "props"],
                    "additionalProperties": False,
                },
            },
            "main": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "componentName": {"type": "string"},
                        "moduleType": {"type": "string"},
                        "title": {"type": "string"},
                        "props": {"type": "object"},
                    },
                    "required": ["id", "componentName", "moduleType", "title", "props"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["sidebar", "main"],
        "additionalProperties": False,
    },
}


# ---------------------------------------------------------------------------
# 配置解析
# ---------------------------------------------------------------------------
def _get_user_ai_config(user: User) -> tuple[str | None, AIModel | None]:
    """
    获取用户的AI配置。
    优先级（模型）：用户 AISetting.ai_model > AIModel.is_default=True 的全局默认 > DEFAULT_MODEL_SLUG
    优先级（Key）：用户 api_keys[str(model.id)] > SYSTEM_DEFAULT_API_KEY（MINIMAX_API_KEY / DEEPSEEK_API_KEY）
    返回 (api_key, model_object)
    """
    user_setting = None
    try:
        user_setting = user.ai_setting
    except AISetting.DoesNotExist:
        logger.info("用户 %s 没有任何AI设置。", user.username)

    # --- 步骤1: 确定模型 ---
    final_model = None
    if user_setting and user_setting.ai_model_id:
        final_model = user_setting.ai_model
        if final_model:
            logger.info("用户 %s 已选择默认模型: %s", user.username, final_model.name)

    if not final_model:
        final_model = (
            AIModel.objects.filter(is_default=True, is_active=True).first()
            or AIModel.objects.filter(model_slug=DEFAULT_MODEL_SLUG, is_active=True).first()
        )
        if final_model:
            logger.info("用户未设置默认模型，使用全局默认: %s", final_model.name)

    if not final_model:
        logger.warning(
            "系统未找到任何可用的默认模型 (is_default=True 或 model_slug=%s)。",
            DEFAULT_MODEL_SLUG,
        )
        return SYSTEM_DEFAULT_API_KEY, None

    # --- 步骤2: 根据确定的模型查找 API Key ---
    api_key = None
    if user_setting and user_setting.api_keys:
        api_key = user_setting.api_keys.get(str(final_model.id))
        if api_key:
            logger.info("找到并使用用户为模型 '%s' 自定义的 API Key。", final_model.name)

    if not api_key:
        logger.info("用户未提供该模型的 Key，回退到系统默认 API Key。")
        api_key = SYSTEM_DEFAULT_API_KEY

    return api_key, final_model


# ---------------------------------------------------------------------------
# 底层 LLM 调用
# ---------------------------------------------------------------------------
def _call_openai_api(
    api_key: str,
    model: AIModel,
    messages: list,
    max_tokens: int,
    temperature: float,
    schema: dict | None = None,
):
    """
    调用 OpenAI 兼容 API，自动处理 JSON 模式。
    schema != None 且 model.supports_json_mode → 使用严格 json_schema 模式；
    失败时降级到 json_object；最后降级到纯文本。
    """
    client = OpenAI(api_key=api_key, base_url=model.base_url)

    def _build_request(use_schema: bool):
        params = {
            "model": model.model_slug,
            "messages": messages,
            "stream": False,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if not model.supports_json_mode:
            return params
        if use_schema and schema is not None:
            params["response_format"] = {"type": "json_schema", "json_schema": schema, "strict": True}
        else:
            params["response_format"] = {"type": "json_object"}
        return params

    # 优先尝试严格 json_schema；如模型/服务端不支持则降级
    try:
        response = client.chat.completions.create(**_build_request(use_schema=True))
    except BadRequestError as e:
        logger.warning("模型 '%s' 不支持 json_schema 严格模式，降级到 json_object: %s", model.name, e)
        response = client.chat.completions.create(**_build_request(use_schema=False))
    except TypeError as e:
        # 某些 OpenAI-compatible SDK 版本不识别 strict 字段
        logger.warning("json_schema 模式构造失败 (%s)，降级到 json_object", e)
        response = client.chat.completions.create(**_build_request(use_schema=False))

    content = response.choices[0].message.content or ""

    if not model.supports_json_mode:
        content = content.strip()
        if content.startswith("```json"):
            content = content[7:]
        if content.endswith("```"):
            content = content[:-3]
        content = content.strip()

    # Sprint 5: 剥离 M3 等带 CoT 模型的 <think>...</think> 泄漏。
    # 处理情形：(a) 整段被 think 包裹 (b) think 块夹在 JSON 前后/中间
    content = _strip_think_blocks(content)

    return json.loads(content)


def _call_openai_api_stream(api_key: str, model: AIModel, messages: list, max_tokens: int, temperature: float):
    client = OpenAI(api_key=api_key, base_url=model.base_url)
    stream = client.chat.completions.create(
        model=model.model_slug,
        messages=messages,
        stream=True,
        max_tokens=max_tokens,
        temperature=temperature
    )
    raw_iter = (chunk.choices[0].delta.content or "" for chunk in stream)
    # Sprint 5: 过滤掉 M3 / DeepSeek-R1 等带 CoT 模型泄漏的 <think>...</think> 块
    return ThinkingFilterStream(raw_iter)


# ---------------------------------------------------------------------------
# 业务函数
# ---------------------------------------------------------------------------
def generate_first_question(job_position: str, user: User, resume_text: str = None) -> str:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return "系统AI服务未配置或模型不存在。"

    system_prompt = _ZH_RULE + "\n\n你是一位顶尖公司的资深技术面试官，以提问精准、深入、专业著称。你的任务是开启一场关于特定岗位的面试。"
    if resume_text:
        user_prompt = (
            f"我正在应聘 '{job_position}' 岗位。这是我的简历内容：\n\n"
            f"--- 简历开始 ---\n{resume_text}\n--- 简历结束 ---\n\n"
            "请仔细阅读我的简历，并提出一个有针对性的开场问题。"
            "请返回只包含 question 字段的 JSON 对象。"
        )
    else:
        user_prompt = (
            f"我正在应聘 '{job_position}' 岗位，但未提供简历。"
            "请为我生成一个通用但热情的开场问题，要求我进行一个简洁的自我介绍。"
            "请返回只包含 question 字段的 JSON 对象。"
        )

    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        ai_response = _call_openai_api(api_key, model, messages, 300, 0.7, schema=QUESTION_SCHEMA)
        return ai_response.get("question") or "你好，请做个自我介绍吧。"
    except Exception as e:
        logger.exception("调用 AI 生成第一问时发生错误: %s", e)
        return (
            f"你好，欢迎参加 {job_position} 的面试。很抱歉，我的AI大脑暂时出了一点小问题。"
            "不过没关系，我们可以从一个经典问题开始：请先做一个简单的自我介绍吧。"
        )


def analyze_answer(job_position: str, question: str, answer: str, user: User) -> str:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return "AI服务未配置，无法生成简评。"

    system_prompt = _ZH_RULE + "\n\n你是一位专业的面试官，任务是根据候选人的回答给出一个简短、有建设性的评价。"
    user_prompt = (
        f"我正在面试 '{job_position}' 岗位。\n"
        f"面试官提问: {question}\n"
        f"我的回答: {answer}\n\n"
        "请对我的回答给出一个大约50-100字的简评。直接返回评价本身，不要包含多余内容。"
    )
    try:
        client = OpenAI(api_key=api_key, base_url=model.base_url)
        response = client.chat.completions.create(
            model=model.model_slug,
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            stream=False,
            max_tokens=200,
            temperature=0.6
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("调用 AI 生成简评时发生错误: %s", e)
        return "AI 在分析时遇到了一点小问题。"


def generate_next_question_stream(job_position: str, interview_history: list, user: User):
    """
    Sprint 3 优化：
    - 仅取最近 K=3 轮历史喂给 LLM，避免 question_count 较大时 prompt 二次方增长。
    - 每个 answer 截断到 800 字符。
    """
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        yield "AI服务未配置。"
        return

    MAX_TURNS_IN_PROMPT = 3
    PER_ANSWER_CHAR_CAP = 800

    recent_history = interview_history[-MAX_TURNS_IN_PROMPT:] if interview_history else []
    history_prompt_part = ""
    for turn in recent_history:
        ans = (turn.get('answer') or '').strip()
        if len(ans) > PER_ANSWER_CHAR_CAP:
            ans = ans[:PER_ANSWER_CHAR_CAP] + "…"
        history_prompt_part += f"面试官: {turn['question']}\n我: {ans}\n\n"
    system_prompt = _ZH_RULE + "\n\n你是一位专业的AI面试官，任务是根据对话历史提出下一个有深度的追问。直接返回问题本身。"
    user_prompt = f"这是关于 '{job_position}' 的面试历史 (最近 {len(recent_history)} 轮):\n{history_prompt_part}\n现在，请提出你的下一个问题。"

    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        yield from _call_openai_api_stream(api_key, model, messages, 500, 0.8)
    except Exception as e:
        logger.exception("调用 AI 生成下一问时发生错误: %s", e)
        yield "请谈谈你遇到的最大的技术挑战是什么？"


# --- [核心改造 1/3] 情绪数据文本描述 ---
def _summarize_emotion_data(analysis_data: list) -> str:
    if not analysis_data:
        return "无情绪数据。"

    emotion_map: dict[str, str] = {
        'neutral': '平静', 'happy': '开心', 'sad': '悲伤', 'angry': '生气',
        'fearful': '害怕', 'disgusted': '厌恶', 'surprised': '惊讶',
    }

    primary_emotions = []
    for frame in analysis_data:
        emotions = frame.get('emotions', {})
        if emotions:
            top_emotion = max(emotions, key=emotions.get)
            primary_emotions.append(emotion_map.get(top_emotion, '未知'))

    if not primary_emotions:
        return "情绪稳定。"

    from collections import Counter
    emotion_counts = Counter(primary_emotions)
    summary = ", ".join([f"{emotion}({count}次)" for emotion, count in emotion_counts.most_common(3)])
    return f"主要情绪表现: {summary}。"


# --- [核心改造 2/3] 最终报告 ---
def generate_final_report(job_position: str, interview_history: list, user: User, resume_text: str = None) -> dict:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return {"error": "AI服务未配置，无法生成报告。"}

    history_prompt_part = ""
    PER_ANSWER_CHAR_CAP_FINAL = 1500  # 最终报告允许的每条答案长度
    for i, turn in enumerate(interview_history):
        emotion_summary = _summarize_emotion_data(turn.get('analysis_data', []))
        ans = (turn.get('answer') or '').strip()
        if len(ans) > PER_ANSWER_CHAR_CAP_FINAL:
            ans = ans[:PER_ANSWER_CHAR_CAP_FINAL] + "…(已截断)"
        history_prompt_part += f"--- 问题 {i + 1} ---\n"
        history_prompt_part += f"面试官提问: {turn['question']}\n"
        history_prompt_part += f"我的回答: {ans}\n"
        history_prompt_part += f"回答期间情绪总结: {emotion_summary}\n\n"

    resume_prompt_part = "该候选人未提供简历。"
    if resume_text:
        resume_prompt_part = f"--- 候选人简历 ---\n{resume_text}\n--- 简历结束 ---\n"

    system_prompt = _ZH_RULE + "\n\n你是一位顶级的职业规划师和面试分析专家，拥有多年的HR和技术面试官经验。你的任务是基于候选人的**简历**、**完整的面试记录**以及**每道题回答时的情绪变化**，进行一次全面、深度、富有洞察力的评估。你的分析必须体现出你综合了所有信息，例如，指出回答中的亮点是否在简历中有所体现，或者情绪波动是否与问题难度相关。严格按 JSON Schema 返回结果，不要包含 JSON 以外的任何文本。"

    user_prompt = (
        f"我刚刚完成了一场关于 '{job_position}' 岗位的模拟面试，请生成综合评估报告。\n\n"
        f"{resume_prompt_part}\n\n"
        f"--- 面试记录 (含情绪总结) ---\n{history_prompt_part}--- 面试记录结束 ---\n\n"
        "所有评分都是 0-100 整数或 0-5 小数；"
        "在 strength_analysis 和 weakness_analysis 中，分析必须明确关联到具体简历内容或面试问答；"
        "star_analysis 数组按面试问题顺序逐项输出，每个问题对应一个对象。"
    )

    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        report_data = _call_openai_api(
            api_key, model, messages, 4096, 0.5, schema=FINAL_REPORT_SCHEMA
        )

        if 'overall_score' in report_data:
            try:
                report_data['overall_score'] = int(report_data['overall_score'])
            except (ValueError, TypeError):
                report_data['overall_score'] = 0
        if 'ability_scores' in report_data and isinstance(report_data.get('ability_scores'), list):
            for item in report_data['ability_scores']:
                try:
                    item['score'] = float(item.get('score', 0))
                except (ValueError, TypeError):
                    item['score'] = 0
        return report_data
    except Exception as e:
        logger.exception("调用 AI 生成最终报告时发生错误: %s", e)
        return {"error": f"生成报告失败: {e}"}


# --- [核心改造 3/3] STAR 参考答案 ---
def generate_reference_answer_for_question(job_position: str, question: str, user: User,
                                           resume_text: str = None) -> str:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return "AI 服务未配置，无法生成参考答案。"

    system_prompt = _ZH_RULE + "\n\n你是一位经验极其丰富的资深技术专家和面试官，现在需要扮演一位明星候选人。你的任务是针对一个具体问题，给出一个逻辑清晰、内容详实、并严格遵循 STAR 法则的完美回答。"

    resume_context = "我没有提供简历。"
    if resume_text:
        resume_context = f"请参考我的简历：\n{resume_text}"

    user_prompt = (
        f"我正在面试 '{job_position}' 岗位。\n"
        f"{resume_context}\n\n"
        f"面试官的问题是：\n"
        f"--- 问题开始 ---\n{question}\n--- 问题结束 ---\n\n"
        "请为我生成这份问题的“专家级”参考答案。要求：\n"
        "1. 如果是行为面试题，必须严格遵循 STAR 法则，每个部分都要清晰明了。\n"
        "2. 内容要具体、有深度，最好包含量化的结果。\n"
        "3. 直接返回答案文本，不需要任何额外的问候或解释。"
    )
    try:
        client = OpenAI(api_key=api_key, base_url=model.base_url)
        response = client.chat.completions.create(
            model=model.model_slug,
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            stream=False,
            max_tokens=1024,
            temperature=0.6
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.exception("调用 AI 生成参考答案时发生错误: %s", e)
        return "抱歉，AI 在思考参考答案时遇到了一点小问题。"


def polish_description_by_ai(original_html: str, user: User, job_position: str = None) -> str:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return "<p>AI 服务未配置，无法进行润色。</p>"

    system_prompt = _ZH_RULE + "\n\n你是一位顶级的简历优化专家和资深 HR，尤其擅长使用 STAR 法则优化工作和项目描述。规则：必须保持并返回与用户输入完全相同的 HTML 结构（如 <ul>, <li>），只修改文本内容。"
    job_context = f" 这段描述是为应聘 '{job_position}' 岗位准备的。" if job_position else ""
    user_prompt = (
        f"请根据 STAR 法则，优化以下简历描述。{job_context}\n\n"
        f"原始 HTML 内容：\n```html\n{original_html}\n```\n\n"
        "请返回 polished_html 字段为润色后的 HTML 字符串。"
    )

    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        result_json = _call_openai_api(
            api_key, model, messages, 2048, 0.5, schema=POLISHED_HTML_SCHEMA
        )
        return result_json.get("polished_html") or original_html
    except Exception as e:
        logger.exception("调用 AI 进行文本润色时发生错误: %s", e)
        return original_html


def analyze_resume_against_jd(resume_text: str, jd_text: str, user: User) -> dict:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return {"error": "AI 服务未配置，无法进行分析。"}

    system_prompt = _ZH_RULE + "\n\n你是一位顶级的职业规划导师和资深技术招聘官，拥有15年以上的经验，以分析精准、洞察深刻、要求严格著称。你的任务是：像对待一份真实投递的简历一样，基于一份岗位描述（JD）和一份候选人简历，进行一次全面、深度、数据驱动的评估。严格按 JSON Schema 返回结果。"

    user_prompt = (
        f"请严格遵循以下步骤，对提供的简历和JD进行分析。\n\n"
        f"--- 岗位描述 (JD) ---\n{jd_text}\n--- JD 结束 ---\n\n"
        f"--- 候选人简历 ---\n{resume_text}\n--- 简历结束 ---\n\n"
        "分析步骤：\n"
        "1. 从JD中提取5-8个最核心的技术/经验关键词 (jd_keywords)；\n"
        "2. 在简历中识别匹配的关键词 (matched_keywords) 与缺失关键词 (missing_keywords)；\n"
        "3. 评估岗位技能匹配度、项目经验含金量、量化成果、简历专业性 4 个维度，每项 0-5 分；\n"
        "4. 列出 2-3 条简历亮点、2-3 条明显不足；\n"
        "5. 给出 2-4 条针对具体模块的可执行修改建议。"
    )

    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        analysis_report = _call_openai_api(
            api_key, model, messages, 3072, 0.6, schema=RESUME_JD_SCHEMA
        )

        if 'overall_score' in analysis_report and not isinstance(analysis_report['overall_score'], int):
            try:
                analysis_report['overall_score'] = int(analysis_report['overall_score'])
            except (ValueError, TypeError):
                analysis_report['overall_score'] = 0

        if 'ability_scores' in analysis_report and isinstance(analysis_report.get('ability_scores'), list):
            for item in analysis_report['ability_scores']:
                if 'score' in item and not isinstance(item['score'], (int, float)):
                    try:
                        item['score'] = float(item['score'])
                    except (ValueError, TypeError):
                        item['score'] = 0

        return analysis_report

    except Exception as e:
        logger.exception("调用 AI 进行简历分析时发生错误: %s", e)
        return {"error": f"分析失败，AI服务暂时不可用: {e}"}


def generate_resume_by_ai(name: str, position: str, experience_years: str, keywords: str, user: User) -> dict:
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return {"error": "AI 服务未配置"}

    system_prompt = _ZH_RULE + "\n\n你是一位世界顶级的简历撰写专家，任务是根据用户的核心信息，生成一份专业、完整的简历。你必须严格按照 JSON Schema 返回结果，包含 sidebar 与 main 两个区域，每个区域是模块对象数组。模块对象字段：id (uuid 字符串)、componentName、moduleType、title、props (对象)。模块类型建议：BaseInfo / Skills / Summary / WorkExp / Project / Education。所有 id 字段都使用 uuid v4 字符串。"
    user_prompt = (
        f"请为我生成一份简历。我的核心信息如下：\n"
        f"- 姓名: {name}\n"
        f"- 期望岗位: {position}\n"
        f"- 工作年限: {experience_years}\n"
        f"- 其他关键词或个人优势: {keywords}\n\n"
        "请为我生成“基本信息”、“教育背景”、“工作经历”、“项目经历”、“专业技能”和“自我评价”这几个核心模块。"
        "内容需要根据期望岗位进行专业、合理的虚构和扩展，使其看起来真实和有竞争力。"
    )
    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        resume_json = _call_openai_api(
            api_key, model, messages, 4096, 0.8, schema=RESUME_GENERATION_SCHEMA
        )
        return resume_json
    except Exception as e:
        logger.exception("调用 AI 生成简历时发生错误: %s", e)
        return {"error": f"AI 生成失败: {e}"}


# --- 博客 AI 助手 ---
def generate_post_outline(title: str, brief: str, user: User) -> str:
    """根据标题和简介生成 Markdown 大纲（# / ## / ###）。"""
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return "# 暂无大纲\n\nAI 服务未配置。"

    system_prompt = _ZH_RULE + "\n\n你是一名资深技术博主 / 内容编辑，擅长为文章设计清晰、层次分明的结构。请只输出 Markdown 大纲本身，不要任何开场白或解释。"
    user_prompt = (
        f"标题：{title}\n\n"
        + (f"简介/要点：{brief}\n\n" if brief else "")
        + "请生成一份 4-7 节的 Markdown 大纲，使用 # 作为顶级标题，## 作为二级标题，必要时使用 ###。"
        "直接返回大纲文本，不要任何额外解释。"
    )
    try:
        messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        client = OpenAI(api_key=api_key, base_url=model.base_url)
        response = client.chat.completions.create(
            model=model.model_slug,
            messages=messages,
            max_tokens=800,
            temperature=0.7,
        )
        text = (response.choices[0].message.content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        return text or "# 暂无大纲\n\nAI 未返回内容。"
    except Exception as exc:
        logger.exception("生成文章大纲失败: %s", exc)
        return f"# 大纲生成失败\n\n请稍后重试。错误信息：{exc}"


def polish_post_content(content: str, user: User, job_position: str = None) -> str:
    """对 Markdown 文章内容进行整体润色：保持原 Markdown 结构，仅改善措辞。"""
    api_key, model = _get_user_ai_config(user)
    if not api_key or not model:
        return content

    system_prompt = _ZH_RULE + "\n\n你是一位经验丰富的内容编辑，擅长润色技术 / 求职类文章。规则：必须严格保留原文的 Markdown 结构（标题层级、列表、代码块、链接、图片、引用等），只改善段落措辞、逻辑衔接和表达清晰度；不要新增虚构的事实或数据。"
    user_prompt = (
        "请润色以下 Markdown 文章。保持结构不变，只优化措辞和逻辑。\n\n"
        f"--- 原文开始 ---\n{content}\n--- 原文结束 ---\n\n"
        "请直接返回润色后的完整 Markdown 内容，不要任何额外解释。"
    )
    try:
        client = OpenAI(api_key=api_key, base_url=model.base_url)
        response = client.chat.completions.create(
            model=model.model_slug,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=4096,
            temperature=0.5,
        )
        return response.choices[0].message.content.strip() or content
    except Exception as exc:
        logger.exception("润色文章失败: %s", exc)
        return content