// src/directives/sanitize-html.ts
// Sprint 1: 全局 v-sanitize-html 指令。
// 用法：<div v-sanitize-html="someUserInput" />
//       <div v-sanitize-html.strict="someUserInput" />   // 严格模式
//       <div v-sanitize-html.relaxed="someHtml" />      // 允许更多标签
//
// 实现：在 mounted / updated 时用 DOMPurify 清洗后写回 innerHTML。

import type { Directive, DirectiveBinding } from 'vue';
import DOMPurify from 'dompurify';

const RELAXED_CONFIG = {
  ALLOWED_TAGS: [
    'b', 'i', 'em', 'strong', 'u', 's', 'p', 'br', 'span', 'div',
    'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
    'blockquote', 'pre', 'code', 'hr',
    'a', 'img',
    'table', 'thead', 'tbody', 'tr', 'th', 'td',
    // mermaid / katex 输出
    'svg', 'g', 'path', 'rect', 'circle', 'line', 'text', 'foreignObject',
    'marker', 'defs', 'style', 'tspan', 'polyline', 'polygon', 'ellipse',
  ],
  ALLOWED_ATTR: ['href', 'target', 'rel', 'src', 'alt', 'title', 'class', 'style',
    'viewBox', 'xmlns', 'd', 'fill', 'stroke', 'stroke-width', 'transform',
    'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
    'width', 'height', 'preserveAspectRatio', 'marker-end', 'marker-start',
    'opacity', 'data-*'],
  ADD_ATTR: ['target="_blank"', 'rel="noopener noreferrer"'],
  ALLOWED_URI_REGEXP: /^(?:(?:https?|mailto|tel):|[^a-z]|[a-z+.\-]+(?:[^a-z+.\-:]|$))/i,
};

const STRICT_CONFIG = {
  ALLOWED_TAGS: ['p', 'br', 'strong', 'em', 'b', 'i', 'ul', 'ol', 'li', 'h3', 'h4', 'blockquote'],
  ALLOWED_ATTR: [],
};

function apply(el: HTMLElement, binding: DirectiveBinding<any>) {
  const value = binding.value;
  if (value == null) {
    el.innerHTML = '';
    return;
  }
  let config = RELAXED_CONFIG;
  if (binding.modifiers.strict) {
    config = STRICT_CONFIG;
  }
  el.innerHTML = DOMPurify.sanitize(String(value), config);
}

export const vSanitizeHtml: Directive<HTMLElement, any> = {
  mounted: apply,
  updated: apply,
};

export default vSanitizeHtml;
