import { useEffect, useRef } from 'react';
import { FileText } from 'lucide-react';

export default function Sources({ sources, citedIndexes, openIndex, onToggle }) {
  const open = sources[openIndex];
  const passageRef = useRef(null);

  useEffect(() => {
    passageRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [openIndex]);

  return (
    <div className="ms-md-5 ps-md-2 mt-2">
      <div className="d-flex flex-wrap align-items-center gap-2">
        <span className="text-secondary small me-1">Sources:</span>
        {citedIndexes.map(index => (
          <button
            key={index}
            type="button"
            className={`source-badge d-flex align-items-center gap-1 ${index === openIndex ? 'active' : ''}`}
            aria-expanded={index === openIndex}
            onClick={() => onToggle(index)}
          >
            <FileText size={12} />
            [{index + 1}] {sources[index].document_name} (Pg {sources[index].page_number})
          </button>
        ))}
      </div>
      {open && <div ref={passageRef} className="source-passage mt-2">{open.chunk_text}</div>}
    </div>
  );
}
