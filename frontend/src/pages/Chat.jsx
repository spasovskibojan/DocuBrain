import { useState, useRef, useEffect } from 'react';
import { Send, Bot, Trash2 } from 'lucide-react';
import ChatMessage from '../components/ChatMessage';
import useDocuments from '../hooks/useDocuments';
import api from '../services/api';
import { askQuestion, getPendingQuestion } from '../services/chat';
import { errorMessage } from '../services/errors';

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true';
const SLOW_ANSWER_MS = 5000;
const MAX_QUESTION_LENGTH = 2000;
const GREETING = {
  role: 'ai',
  content: DEMO_MODE
    ? 'Hello! Ask me anything about the sample contracts, invoices and annual report, or upload your own PDF.'
    : 'Hello! Ask me anything about the documents you uploaded.',
  sources: null,
};

export default function Chat() {
  const [messages, setMessages] = useState([GREETING]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const { documents, error: documentsError } = useDocuments();
  const [sampleQuestions, setSampleQuestions] = useState(null);
  const [isSlow, setIsSlow] = useState(false);
  const [selectedDocId, setSelectedDocId] = useState('');
  const endOfMessagesRef = useRef(null);
  const busy = loading || historyLoading;

  useEffect(() => {
    let cancelled = false;

    const loadHistory = async () => {
      const pending = getPendingQuestion();
      let history = [];
      try {
        const res = await api.get('/query/history');
        history = res.data || [];
      } catch (err) {
        if (!cancelled) setHistoryError(errorMessage(err, 'Failed to load your chat history.'));
      }
      if (cancelled) return;

      setMessages([
        GREETING,
        ...history.flatMap(item => [
          { role: 'user', content: item.question, sources: null },
          { role: 'ai', content: item.answer, sources: item.source_chunks },
        ]),
      ]);
      setHistoryLoading(false);

      const isAnswered = history.at(-1)?.question === pending?.question;
      if (!pending || isAnswered) return;
      setMessages(prev => [...prev, { role: 'user', content: pending.question, sources: null }]);
      setLoading(true);
      const reply = await pending.reply;
      if (cancelled) return;
      setMessages(prev => [...prev, reply]);
      setLoading(false);
    };

    loadHistory();
    if (DEMO_MODE) {
      api.get('/query/samples')
        .then(res => setSampleQuestions(res.data || []))
        .catch(err => console.error('Failed to load sample questions', err));
    }
    return () => {
      cancelled = true;
    };
  }, []);

  const handleClearChat = async () => {
    if (!window.confirm('Are you sure you want to clear your chat history?')) return;
    
    try {
      await api.delete('/query/history');
      setMessages([GREETING]);
      setHistoryError('');
    } catch (err) {
      setHistoryError(errorMessage(err, 'Failed to clear your chat history.'));
    }
  };

  useEffect(() => {
    endOfMessagesRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSend = (e) => {
    e.preventDefault();
    if (!input.trim() || busy) return;

    setInput('');
    sendMessage(input, selectedDocId || null);
  };

  const sendMessage = async (userMessage, documentId) => {
    setMessages(prev => [...prev, { role: 'user', content: userMessage, sources: null }]);
    setLoading(true);
    const slowTimer = setTimeout(() => setIsSlow(DEMO_MODE), SLOW_ANSWER_MS);

    const reply = await askQuestion(userMessage, documentId);
    setMessages(prev => [...prev, reply]);
    if (reply.failed) setInput(current => current || userMessage);
    clearTimeout(slowTimer);
    setIsSlow(false);
    setLoading(false);
  };

  return (
    <div className="container chat-page">
      <div className="glass-card d-flex flex-column h-100 overflow-hidden">
        <div className="p-3 p-md-4 border-bottom d-flex flex-wrap justify-content-between align-items-center gap-2" style={{borderColor: 'var(--border-color)'}}>
          <h5 className="mb-0 fw-bold d-flex align-items-center gap-2">
            <Bot className="text-primary" /> AI Assistant
          </h5>
          <div className="d-flex align-items-center gap-2">
            <select
              className="form-select form-select-sm"
              style={{maxWidth: '240px'}}
              value={selectedDocId}
              onChange={e => setSelectedDocId(e.target.value)}
              aria-label="Documents to search"
            >
              <option value="">All documents</option>
              {documents.map(doc => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}
            </select>
            <button
              onClick={handleClearChat}
              className="btn btn-sm btn-outline-danger d-flex align-items-center gap-1"
              title="Clear Chat History"
              disabled={busy}
            >
              <Trash2 size={14} /> Clear
            </button>
          </div>
        </div>

        <div className="flex-grow-1 overflow-auto p-3 p-md-4 d-flex flex-column gap-4">
          {messages.map((msg, idx) => <ChatMessage key={idx} {...msg} />)}
          {loading && (
            <div className="d-flex align-items-end gap-2">
              <div className="chat-avatar bg-primary bg-opacity-25 rounded-circle"><Bot size={16} className="text-primary" /></div>
              <div className="chat-ai text-secondary">
                <div className="spinner-grow spinner-grow-sm me-1" role="status"></div>
                <div className="spinner-grow spinner-grow-sm me-1" role="status"></div>
                <div className="spinner-grow spinner-grow-sm" role="status"></div>
                {isSlow && <div className="small mt-2">This demo runs on a small free server, so a new question can take up to a minute.</div>}
              </div>
            </div>
          )}
          <div ref={endOfMessagesRef} />
        </div>

        <div className="p-3 border-top" style={{backgroundColor: '#f1f5f9', borderColor: 'var(--border-color)'}}>
          {(historyError || documentsError) && <div className="alert alert-danger py-2 small">{historyError || documentsError}</div>}
          {sampleQuestions?.length === 0 && (
            <p className="text-secondary small mb-2">
              The sample questions are hidden because you added or removed a document.
            </p>
          )}
          {sampleQuestions?.length > 0 && (
            <div className="sample-questions">
              {sampleQuestions.map(question => (
                <button
                  key={question}
                  type="button"
                  className="btn btn-sm btn-outline-primary rounded-pill text-start"
                  onClick={() => sendMessage(question, null)}
                  disabled={busy}
                >
                  {question}
                </button>
              ))}
            </div>
          )}
          <form onSubmit={handleSend} className="d-flex gap-2">
            <input
              type="text"
              className="form-control rounded-pill px-4"
              placeholder="Ask a question about your documents..."
              aria-label="Your question"
              maxLength={MAX_QUESTION_LENGTH}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              style={{backgroundColor: '#ffffff', color: 'var(--text-primary)', border: '1px solid var(--border-color)'}}
            />
            <button 
              type="submit" 
              aria-label="Send question"
              className="btn btn-primary rounded-circle d-flex align-items-center justify-content-center flex-shrink-0 p-0"
              style={{width: '46px', height: '46px'}}
              disabled={!input.trim() || busy}
            >
              <Send size={18} />
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
