import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

const components = {
  table: ({ children }) => (
    <div className="table-responsive">
      <table className="table table-sm table-bordered align-middle mb-2">{children}</table>
    </div>
  ),
  // An image address in an uploaded document could send its text to another server
  img: () => null,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
};

const CODE_OR_CITATION = /(```[\s\S]*?```|`[^`]*`)|\[(\d+)\]/g;

// Turns [n] markers outside code into links so they can be rendered as citation chips
function linkCitations(text, sources) {
  if (!sources?.length) return text;
  return text.replace(CODE_OR_CITATION, (marker, code, n) =>
    !code && sources[n - 1] ? `[${n}](#source-${n})` : marker
  );
}

// The models put <br> in table cells; raw HTML is not rendered
function dropLineBreakTags(text) {
  return text.replace(/\s*<br\s*\/?>\s*/gi, ' ');
}

export default function Markdown({ children, sources, onCitationClick }) {
  const citationComponents = {
    ...components,
    a: ({ href, children: label }) => {
      if (!href?.startsWith('#source-')) return components.a({ href, children: label });

      const index = Number(href.slice(8)) - 1;
      const source = sources?.[index];
      if (!source) return label;
      return (
        <sup>
          <button
            type="button"
            className="citation"
            title={`${source.document_name} (Pg ${source.page_number})`}
            aria-label={`Show source ${index + 1}`}
            onClick={() => onCitationClick?.(index)}
          >
            {label}
          </button>
        </sup>
      );
    },
  };

  return (
    <div className="markdown-body">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={citationComponents}>
        {linkCitations(dropLineBreakTags(children || ''), sources)}
      </ReactMarkdown>
    </div>
  );
}
