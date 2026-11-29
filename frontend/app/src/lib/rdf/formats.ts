/**
 * 本体源码格式的展示元数据（#405）。
 *
 * 后端 `/api/ontology/source` 会回传 `format` / `media_type` / `extension`；
 * 前端只维护一份「格式 → 高亮器 / 下载兜底」的映射，避免每个弹窗各写一遍。
 */

export interface SourceFormatMeta {
  /** 高亮器选择：xml / turtle / plain（JSON-LD 明确降级为纯文本）。 */
  highlight: 'xml' | 'turtle' | 'plain';
  /** 下载 MIME。 */
  mediaType: string;
  /** 文件名缺扩展名时的兜底。 */
  extension: string;
  /** 给人看的格式名。 */
  label: string;
}

const FORMATS: Record<string, SourceFormatMeta> = {
  xml: { highlight: 'xml', mediaType: 'application/rdf+xml', extension: '.owl', label: 'RDF/XML' },
  turtle: { highlight: 'turtle', mediaType: 'text/turtle', extension: '.ttl', label: 'Turtle' },
  nt: { highlight: 'turtle', mediaType: 'application/n-triples', extension: '.nt', label: 'N-Triples' },
  n3: { highlight: 'turtle', mediaType: 'text/n3', extension: '.n3', label: 'Notation3' },
  'json-ld': { highlight: 'plain', mediaType: 'application/ld+json', extension: '.jsonld', label: 'JSON-LD' },
};

export function sourceMeta(format?: string | null): SourceFormatMeta {
  return FORMATS[format ?? 'xml'] ?? FORMATS.xml;
}

/** 按文件名猜格式（本地选文件时用；最终以后端回传为准）。 */
export function formatFromName(name: string): string | null {
  const lower = name.toLowerCase();
  if (lower.endsWith('.owl') || lower.endsWith('.rdf') || lower.endsWith('.xml')) return 'xml';
  if (lower.endsWith('.ttl')) return 'turtle';
  if (lower.endsWith('.nt')) return 'nt';
  if (lower.endsWith('.n3')) return 'n3';
  if (lower.endsWith('.jsonld') || lower.endsWith('.json')) return 'json-ld';
  return null;
}

/** 后端支持的源码扩展名（上传框 accept 用）。 */
export const SOURCE_ACCEPT = '.owl,.rdf,.xml,.ttl,.nt,.n3,.jsonld';
