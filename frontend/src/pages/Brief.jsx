import { useState } from 'react';
import { Zap } from 'lucide-react';
import DocumentSelect from '../components/DocumentSelect';
import Markdown from '../components/Markdown';
import useDocuments from '../hooks/useDocuments';
import api from '../services/api';
import { errorMessage } from '../services/errors';

export default function Brief() {
  const { documents, loading, error: documentsError } = useDocuments();
  const [selectedDocId, setSelectedDocId] = useState('');
  const [generating, setGenerating] = useState(false);
  const [result, setResult] = useState(null);
  const [isPartial, setIsPartial] = useState(false);
  const [error, setError] = useState('');

  const selectDocument = (id) => {
    setSelectedDocId(id);
    setResult(null);
    setError('');
  };

  const handleGenerate = async (e) => {
    e.preventDefault();
    if (!selectedDocId) return;
    setGenerating(true);
    setError('');
    setResult(null);

    try {
      const res = await api.post(`/workflows/executive-brief?document_id=${selectedDocId}`);
      setResult(res.data.brief);
      setIsPartial(res.data.is_partial);
    } catch (err) {
      setError(errorMessage(err, 'Failed to generate brief.'));
    } finally {
      setGenerating(false);
    }
  };

  return (
    <div className="container py-4">
      <h2 className="fw-bold mb-4 d-flex align-items-center gap-2">
        <Zap className="text-danger" size={28} /> Executive Brief
      </h2>
      
      <div className="row g-4">
        <div className="col-md-4">
          <div className="glass-card p-4">
            <h5 className="fw-bold mb-3">Target Document</h5>
            <form onSubmit={handleGenerate}>
              <DocumentSelect
                label="Document"
                documents={documents}
                loading={loading}
                error={documentsError}
                value={selectedDocId}
                onChange={selectDocument}
                disabled={generating}
              />
              <button className="btn btn-primary w-100" disabled={!selectedDocId || generating}>
                {generating ? 'Analyzing...' : 'Generate Brief'}
              </button>
            </form>
            {(error || documentsError) && <div className="alert alert-danger mt-3 py-2 small">{error || documentsError}</div>}
          </div>
        </div>
        <div className="col-md-8">
          <div className="glass-card p-4 h-100">
            <h5 className="fw-bold mb-3">AI Summary</h5>
            {result && isPartial && (
              <div className="alert alert-warning py-2 small">Only part of the document was read, so some facts may be missing.</div>
            )}
            <div className="bg-light rounded p-3" style={{minHeight: '200px'}}>
              {result ? <Markdown>{result}</Markdown> : (generating ? 'Reading document...' : 'Waiting for document...')}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
