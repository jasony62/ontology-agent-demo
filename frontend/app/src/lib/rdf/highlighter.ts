/**
 * Lightweight regex-based XML/RDF syntax highlighter.
 *
 * Returns an array of React elements with inline color spans.
 * No dependencies — just regex + React.createElement.
 */
import { createElement, Fragment } from 'react';
import type { ReactNode } from 'react';
import { sourceMeta } from './formats';

interface HighlightTheme {
  tag: string;       // XML tag names (<owl:Class>)
  attr: string;      // attribute names (rdf:about=)
  string: string;    // quoted values ("...")
  comment: string;   // <!-- ... -->
  namespace: string; // namespace prefixes (rdf:, owl:, xmlns:)
  text: string;      // default text color
}

export const RDF_HIGHLIGHT_DARK: HighlightTheme = {
  tag: '#569CD6',       // blue — tags
  attr: '#9CDCFE',      // light blue — attributes
  string: '#CE9178',    // orange — string values
  comment: '#6A9955',   // green — comments
  namespace: '#C586C0', // purple — namespace prefixes
  text: '#D4D4D4',      // gray — default
};

export const RDF_HIGHLIGHT_LIGHT: HighlightTheme = {
  tag: '#0000FF',       // blue
  attr: '#FF0000',      // red — matches VS Code light XML
  string: '#A31515',    // dark red
  comment: '#008000',   // green
  namespace: '#800080', // purple
  text: '#333333',      // dark gray
};

/**
 * Tokenize an RDF/XML string into highlighted React nodes.
 *
 * The regex picks off, in order:
 *  1. Comments   <!-- ... -->
 *  2. Tags       <...>  (opening, closing, self-closing)
 *  3. Plain text between tags
 */
export function highlightRdf(rdf: string, theme: HighlightTheme): ReactNode {
  const tokens: ReactNode[] = [];
  let key = 0;

  // Master pattern: comments | tags | text-between-tags
  const MASTER = /(<!--[\s\S]*?-->)|(<\/?[^>]+\/?>)|([^<]+)/g;
  let match: RegExpExecArray | null;

  while ((match = MASTER.exec(rdf)) !== null) {
    const [full, comment, tag, text] = match;

    if (comment) {
      tokens.push(span(key++, theme.comment, comment));
    } else if (tag) {
      tokens.push(highlightTag(tag, theme, key));
      key += 100; // leave room for sub-keys
    } else if (text) {
      tokens.push(span(key++, theme.text, text));
    } else if (full) {
      tokens.push(span(key++, theme.text, full));
    }
  }

  return createElement(Fragment, null, ...tokens);
}

/**
 * Highlight the interior of an XML tag: tag name, namespace prefix,
 * attributes, and quoted values.
 */
function highlightTag(tag: string, theme: HighlightTheme, baseKey: number): ReactNode {
  const parts: ReactNode[] = [];
  let k = baseKey;

  // Pattern for inside a tag:
  //   1. Quoted strings (single or double)
  //   2. Namespace prefix + colon (e.g. rdf:, owl:, xmlns:)
  //   3. Tag name at start (after < or </)
  //   4. Attribute name before =
  //   5. Everything else (punctuation: < > / = etc.)
  const TAG_INNER = /("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|([\w.-]+)(:)([\w.-]+)|([</?!]+)|([\w.-]+(?==))|([=>/\s]+)/g;

  let innerMatch: RegExpExecArray | null;
  let lastIndex = 0;

  while ((innerMatch = TAG_INNER.exec(tag)) !== null) {
    // Any skipped characters
    if (innerMatch.index > lastIndex) {
      parts.push(span(k++, theme.text, tag.slice(lastIndex, innerMatch.index)));
    }
    lastIndex = innerMatch.index + innerMatch[0].length;

    const [, quoted, nsPrefix, colon, localName, punct, attrName, rest] = innerMatch;

    if (quoted) {
      parts.push(span(k++, theme.string, quoted));
    } else if (nsPrefix && colon && localName) {
      // namespace:localName — e.g. rdf:about, owl:Class
      parts.push(span(k++, theme.namespace, nsPrefix));
      parts.push(span(k++, theme.tag, colon));
      parts.push(span(k++, theme.tag, localName));
    } else if (punct) {
      parts.push(span(k++, theme.tag, punct));
    } else if (attrName) {
      parts.push(span(k++, theme.attr, attrName));
    } else if (rest) {
      parts.push(span(k++, theme.text, rest));
    }
  }

  // Remaining tail
  if (lastIndex < tag.length) {
    parts.push(span(k++, theme.text, tag.slice(lastIndex)));
  }

  return createElement(Fragment, { key: baseKey }, ...parts);
}

function span(key: number, color: string, text: string): ReactNode {
  return createElement('span', { key, style: { color } }, text);
}

/**
 * Turtle / N-Triples 的词法高亮（#405）。
 *
 * 与 RDF/XML 高亮分开：拿 XML 的「标签 / 属性」规则去套 Turtle 会整段
 * 不上色或错位。这里只做词法着色，不校验语法——显示用，不承担解析职责。
 * 顺序很重要：注释 → 字符串 → IRI → 前缀名 → 关键字 → 数字 → 标点。
 */
const TURTLE_MASTER =
  /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')|(<[^>]*>)|(@?[A-Za-z][\w.-]*:[A-Za-z_][\w.-]*|:[A-Za-z_][\w.-]*)|(@prefix\b|@base\b|\bPREFIX\b|\bBASE\b)|(\ba\b)|([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|([.;,\[\]()])|(\s+)|([^\s]+)/g;

export function highlightTurtle(turtle: string, theme: HighlightTheme): ReactNode {
  const tokens: ReactNode[] = [];
  let key = 0;
  let match: RegExpExecArray | null;
  TURTLE_MASTER.lastIndex = 0;

  while ((match = TURTLE_MASTER.exec(turtle)) !== null) {
    const [, comment, str, iri, prefixed, keyword, keywordA, number, punct, space, rest] = match;
    if (comment) {
      tokens.push(span(key++, theme.comment, comment));
    } else if (str) {
      tokens.push(span(key++, theme.string, str));
    } else if (iri) {
      tokens.push(span(key++, theme.tag, iri));
    } else if (prefixed) {
      const colon = prefixed.indexOf(':');
      const prefix = prefixed.slice(0, colon);
      const local = prefixed.slice(colon + 1);
      if (prefix) tokens.push(span(key++, theme.namespace, prefix));
      tokens.push(span(key++, theme.tag, ':'));
      if (local) tokens.push(span(key++, theme.tag, local));
    } else if (keyword || keywordA) {
      tokens.push(span(key++, theme.attr, keyword || keywordA));
    } else if (number) {
      tokens.push(span(key++, theme.string, number));
    } else if (punct || space || rest) {
      tokens.push(span(key++, theme.text, punct || space || rest));
    } else {
      tokens.push(span(key++, theme.text, match[0]));
    }
  }

  return createElement(Fragment, null, ...tokens);
}

/**
 * 按实际格式选择高亮器；JSON-LD 等没有专用词法器的格式明确降级为纯文本，
 * 保证「整段错位」不会发生（issue §四.2 允许降级，不允许错位）。
 */
export function highlightSource(
  text: string,
  format: string | null | undefined,
  theme: HighlightTheme,
): ReactNode {
  const meta = sourceMeta(format);
  if (meta.highlight === 'xml') return highlightRdf(text, theme);
  if (meta.highlight === 'turtle') return highlightTurtle(text, theme);
  return createElement(Fragment, null, span(0, theme.text, text));
}
