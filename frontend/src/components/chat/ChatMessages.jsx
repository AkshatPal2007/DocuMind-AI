export function UserMessage({ text }) {
  return (
    <div className="flex flex-col gap-2 max-w-3xl ml-auto animate-fadeIn">
      <div className="flex items-center justify-end gap-2 text-text-secondary mb-1">
        <span className="text-[11px] font-bold tracking-[0.05em] uppercase">User</span>
        <span className="material-symbols-outlined text-[16px]">person</span>
      </div>
      <div className="bg-surface-raised border border-border p-4 rounded-lg rounded-tr-none text-text-primary text-[14px] break-words">
        {text}
      </div>
    </div>
  );
}

export function AIMessage({ text, metadata, sources }) {
  const heading = metadata?.status === 'retrieval_only' ? 'Retrieved passages' : 'Source excerpts';

  return (
    <div className="max-w-4xl mr-auto w-full relative animate-fadeIn">
      <div className="absolute left-[-16px] top-8 bottom-0 w-1 bg-accent" />
      <div className="flex items-center gap-2 text-accent mb-2">
        <span className="material-symbols-outlined text-[16px]">memory</span>
        <span className="text-[11px] font-bold tracking-[0.05em] uppercase">DocuMind</span>
      </div>
      <div className="bg-surface-raised border border-border p-5 rounded-lg rounded-tl-none text-text-primary text-[14px]">
        {sources?.length ? (
          <>
            <h3 className="font-semibold mb-4">{heading}</h3>
            {sources.map((source, index) => (
              <figure key={index} className="border-l border-accent pl-3 mb-4">
                <blockquote className="whitespace-pre-wrap break-words">{source.content}</blockquote>
                <figcaption className="mt-2 text-[12px] text-text-secondary break-words">
                  <span className="font-semibold text-accent">Source {index + 1}</span>
                  {' · '}{source.source}{source.page != null && (source.page_end > source.page
                    ? ` · Pages ${source.page}–${source.page_end}` : ` · Page ${source.page}`)}
                </figcaption>
              </figure>
            ))}
            <button
              type="button"
              aria-label="Copy excerpts"
              onClick={() => navigator.clipboard.writeText(text)}
              className="text-text-secondary hover:text-accent cursor-pointer"
            >
              <span className="material-symbols-outlined text-[18px]">content_copy</span>
            </button>
          </>
        ) : <p>{text}</p>}
      </div>
    </div>
  );
}

export function LoadingMessage() {
  return (
    <div role="status" className="max-w-4xl w-full bg-surface-raised border border-accent/30 p-5 rounded-lg">
      <div className="flex items-center gap-3">
        <div className="w-5 h-5 border-2 border-accent border-t-transparent rounded-full animate-spin" />
        <span className="text-[14px] text-text-secondary">Finding evidence in your documents…</span>
      </div>
    </div>
  );
}
