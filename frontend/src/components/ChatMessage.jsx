import { useState } from 'react';
import { Bot, User } from 'lucide-react';
import Markdown from './Markdown';
import Sources from './Sources';

function findCitedIndexes(content, sources) {
  const cited = new Set([...content.matchAll(/\[(\d+)\]/g)].map(match => Number(match[1]) - 1));
  return sources.map((_, index) => index).filter(index => cited.has(index));
}

export default function ChatMessage({ role, content, sources }) {
  const [openIndex, setOpenIndex] = useState(null);
  const toggleSource = (index) => setOpenIndex(current => (current === index ? null : index));

  if (role === 'user') {
    return (
      <div className="d-flex align-items-end justify-content-end gap-2">
        <div className="chat-user chat-message" style={{whiteSpace: 'pre-wrap'}}>{content}</div>
        <div className="chat-avatar bg-secondary rounded-circle"><User size={16} className="text-white" /></div>
      </div>
    );
  }

  const citedIndexes = findCitedIndexes(content, sources || []);
  return (
    <div className="d-flex flex-column align-items-start">
      <div className="d-flex align-items-end gap-2 mb-1 mw-100">
        <div className="chat-avatar bg-primary bg-opacity-25 rounded-circle"><Bot size={16} className="text-primary" /></div>
        <div className="chat-ai chat-message">
          <Markdown sources={sources} onCitationClick={toggleSource}>{content}</Markdown>
        </div>
      </div>
      {citedIndexes.length > 0 && (
        <Sources sources={sources} citedIndexes={citedIndexes} openIndex={openIndex} onToggle={toggleSource} />
      )}
    </div>
  );
}
