import type { DomainGuide, McpSyncStatus } from '../api/client';
import DomainGuidePage from './DomainGuidePage';
import PageHeader from './PageHeader';
import type { Breadcrumb } from '../lib/routes';
import { resolveDomainDisplayName } from '../lib/routes';

interface Props {
  guide: DomainGuide | null;
  error: string | null;
  loading: boolean;
  onRetry: () => void;
  domainName?: string;
  breadcrumbs?: Breadcrumb[];
  onImport?: () => void;
  onReloadDomain?: () => void;
  onSwitchDomain?: (domain: string) => void;
  mcpSync?: McpSyncStatus | null;
  onPropose?: (category: string) => void;
  onOpenProof?: (subject?: string) => void;
  onFillSparql?: (query: string) => void;
  onOpenRules?: (slug?: string) => void;
  onOpenRule?: (slug: string) => void;
  /** 嵌在「本体」对象壳（共享 PageHeader + ViewTabs）中时省略本视图页头。 */
  embedded?: boolean;
}

/**
 * 本体 › 说明（#637）：载入原「当前领域」01–03 问 + 三行 TL;DR。
 * 04 问迁到质量视图、05 问迁到接入 MCP 配置、06 问运行态收进页头与口径抽屉；
 * 原 DomainGuidePage 保留完整六问默认行为，供存量测试与兼容入口使用。
 */
export default function OntologyGuideView({
  guide,
  error,
  loading,
  onRetry,
  domainName,
  breadcrumbs,
  onImport,
  onReloadDomain,
  onSwitchDomain,
  mcpSync,
  onPropose,
  onOpenProof,
  onFillSparql,
  onOpenRules,
  onOpenRule,
  embedded = false,
}: Props) {
  const displayName = domainName || resolveDomainDisplayName(guide, null);
  const runtime = guide?.runtime;
  return (
    <div className="ontology-guide-view">
      {!embedded && (
        <PageHeader
          title="说明"
          breadcrumbs={breadcrumbs}
          domainName={displayName}
          subtitle={guide ? `${displayName} · guide v${guide.guide_version}` : '当前领域说明与示例'}
        />
      )}
      {guide && (
        <section className="guide-tldr panel" aria-label="三行速读">
          <h3>三行速读</h3>
          <ul>
            <li><b>它是什么：</b>{guide.profile.summary}</li>
            <li>
              <b>规模：</b>
              {runtime
                ? `${runtime.counts.triples} 三元组 · ${runtime.counts.classes} 类 · ${runtime.counts.individuals} 个体 · 推理新增 ${runtime.counts.inferred}`
                : '—'}
            </li>
            <li><b>怎么用：</b>在 02 区挑一道示例题试跑；变更能力只在 03 区声明，写操作走各自确认流程。</li>
          </ul>
        </section>
      )}
      <DomainGuidePage
        guide={guide}
        error={error}
        loading={loading}
        onRetry={onRetry}
        onImport={onImport}
        onReloadDomain={onReloadDomain}
        onSwitchDomain={onSwitchDomain}
        mcpSync={mcpSync}
        onPropose={onPropose}
        onOpenProof={onOpenProof}
        onFillSparql={onFillSparql}
        sections={['overview', 'examples', 'capabilities']}
        onOpenRules={onOpenRules}
        onOpenRule={onOpenRule}
      />
      <section className="panel ontology-guide-pointers" aria-label="已迁移的章节">
        <p>
          04 问「凭什么可信」与规则文件清单已移至{' '}
          <a href="#/ontology/quality">本体 › 质量</a>；06 问运行态口径也在该页的口径说明抽屉。
        </p>
        <p>
          05 问「怎么接进去」的完整 MCP 配置见{' '}
          <a href="#/access/mcp">接入 › MCP 配置</a>（全站唯一一份配置文本，CQ 概览保留 cq_url 指针）。
        </p>
      </section>
    </div>
  );
}
