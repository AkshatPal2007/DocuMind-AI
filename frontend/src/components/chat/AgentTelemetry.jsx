const RETRIEVAL_MODES = {
  hybrid: 'Keyword + vector search',
  lexical: 'Keyword search',
  lexical_fallback: 'Keyword search · embedding unavailable',
};

const OUTCOMES = {
  verified_excerpts: 'Excerpt ranges verified',
  abstained: 'Insufficient evidence',
  invalid_selection: 'Evidence selection rejected',
  retrieval_only: 'Retrieved passages',
};

export default function AgentTelemetry({ loading, metadata }) {
  const calls = metadata && metadata.embedding_calls + metadata.generation_calls;

  return (
    <aside className="hidden xl:flex w-64 border-l border-border bg-surface flex-col shrink-0">
      <h2 className="px-4 py-3 border-b border-border text-[12px] font-bold text-accent">Query telemetry</h2>
      {loading ? (
        <p role="status" className="p-4 text-[13px] text-text-secondary">Searching documents…</p>
      ) : metadata ? (
        <dl className="p-4 space-y-4 text-[13px]">
          <div>
            <dt className="text-text-secondary">Retrieval</dt>
            <dd>{RETRIEVAL_MODES[metadata.retrieval]}</dd>
            <dd>{metadata.retrieved_chunks} candidates · {metadata.retrieval_ms} ms</dd>
          </div>
          <div>
            <dt className="text-text-secondary">Evidence selection</dt>
            <dd>{OUTCOMES[metadata.status]}</dd>
            {metadata.fallback === 'spend_limit' && <dd>Model spending limit reached or disabled</dd>}
            {metadata.generation_ms !== null && <dd>{metadata.generation_ms} ms</dd>}
          </div>
          <div>
            <dt className="text-text-secondary">Model API calls</dt>
            <dd>{calls} ({metadata.embedding_calls} embedding, {metadata.generation_calls} selection)</dd>
          </div>
        </dl>
      ) : null}
    </aside>
  );
}
