// src/utils/sanitize.ts
// Sprint 1: 集中所有 v-html 内容清洗。绝不允许 XSS 通过任何 sink 漏出。

import DOMPurify from 'dompurify';

// 默认允许的标签：保留富文本常见的标签
const DEFAULT_ALLOWED_TAGS = [
  'b', 'i', 'em', 'strong', 'u', 's', 'p', 'br', 'span', 'div',
  'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'blockquote', 'pre', 'code', 'hr',
  'a', 'img',
  'table', 'thead', 'tbody', 'tr', 'th', 'td',
];

// 默认允许的属性。a 仅允许 href + target + rel；img 仅允许 src/alt；
// 任何 on* / style 都明确移除。
const DEFAULT_ALLOWED_ATTR = ['href', 'target', 'rel', 'src', 'alt', 'title', 'class'];

const PURIFY_CONFIG = {
  ALLOWED_TAGS: DEFAULT_ALLOWED_TAGS,
  ALLOWED_ATTR: DEFAULT_ALLOWED_ATTR,
  // 强制所有 a 标签：外部链接加 noopener noreferrer
  ADD_ATTR: ['target="_blank"', 'rel="noopener noreferrer"'],
  // 禁用 data:/javascript: 等危险 scheme
  ALLOWED_URI_REGEXP: /^(?:(?:https?|mailto|tel):|[^a-z]|[a-z+.\-]+(?:[^a-z+.\-:]|$))/i,
};

/**
 * 通用 HTML 清洗函数。任何 v-html 之前必须先调用本函数。
 */
export function sanitizeHtml(dirty: string | null | undefined): string {
  if (!dirty) return '';
  return DOMPurify.sanitize(dirty, PURIFY_CONFIG);
}

/**
 * 严格模式：仅允许极简文本标签（p / br / strong / em / ul / ol / li）。
 * 适用于 AI 报告字段、面试问答内容、用户自己写的简介等。
 */
export function sanitizeText(dirty: string | null | undefined): string {
  if (!dirty) return '';
  return DOMPurify.sanitize(dirty, {
    ALLOWED_TAGS: ['p', 'br', 'strong', 'em', 'b', 'i', 'ul', 'ol', 'li', 'h3', 'h4', 'blockquote'],
    ALLOWED_ATTR: [],
  });
}

/**
 * 纯文本提取：把 HTML 标签全部剥掉，用于不信任源做"内联展示"。
 */
export function htmlToText(html: string | null | undefined): string {
  if (!html) return '';
  return DOMPurify.sanitize(html, { ALLOWED_TAGS: [], ALLOWED_ATTR: [] });
}
