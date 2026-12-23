import { useState } from 'react';
import { Scale } from 'lucide-react';
import DocumentSelect from '../components/DocumentSelect';
import Markdown from '../components/Markdown';
import useDocuments from '../hooks/useDocuments';
import api from '../services/api';
import { errorMessage } from '../services/errors';

export default function Diff() {
  const { documents, loading, error: documentsError } = useDocuments();
  const [doc1Id, setDoc1Id] = useState('');
  const [doc2Id, setDoc2Id] = useState('');
  const [comparing, setComparing] = useState(false);
  const [result, setResult] = useState(null);
  const [isPartial, setIsPartial] = useState(false);
  const [error, setError] = useState('');

  const selectWith = (setDocId) => (id) => {
    setDocId(id);
    setResult(null);
    setError('');
  };

  const handleCompare = async (e) => {
    e.preventDefault();
    if (!doc1Id || !doc2Id) return;
    setComparing(true);
    setError('');
    setResult(null);

    try {
      const res = await api.post(`/workflows/contract-diff?doc1_id=${doc1Id}&doc2_id=${doc2Id}`);
      setResult(res.data.diff);
      setIsPartial(res.data.is_partial);
    } catch (err) {
      setError(errorMessage(err, 'Failed to compare documents.'));
    } finally {
      setComparing(false);
    }
  };

  return (
    <div className="container py-4">
      <h2 className="fw-bold mb-4 d-flex align-items-center gap-2">
        <Scale className="text-warning" size={28} /> Contract Diff
      </h2>
      
      <div className="row g-4">
        <div className="col-md-4">
          <div className="glass-card p-4">
            <h5 className="fw-bold mb-3">Select Documents</h5>
            <form onSubmit={handleCompare}>
              <DocumentSelect
                label="First document"
                documents={documents}
                loading={loading}
                error={documentsError}
                value={doc1Id}
                onChange={selectWith(setDoc1Id)}
                disabled={comparing}
              />
              <DocumentSelect
                label="Second document"
                documents={documents}
                loading={loading}
                error={documentsError}
                value={doc2Id}
                onChange={selectWith(setDoc2Id)}
                disabled={comparing}
              />

              <button className="btn btn-primary w-100" disabled={!doc1Id || !doc2Id || doc1Id === doc2Id || comparing}>
                {comparing ? 'Auditing...' : 'Compare Documents'}
              </button>
            </form>
            {(error || documentsError) && <div className="alert alert-danger mt-3 py-2 small">{error || documentsError}</div>}
          </div>
        </div>
        <div className="col-md-8">
          <div className="glass-card p-4 h-100">
            <h5 className="fw-bold mb-3">Audit Results</h5>
            {result && isPartial && (
              <div className="alert alert-warning py-2 small">Only part of the documents was read, so some changes may be missing.</div>
            )}
            <div className="bg-light rounded p-3" style={{minHeight: '200px'}}>
              {result ? <Markdown>{result}</Markdown> : (comparing ? 'Comparing the documents...' : 'Waiting for documents...')}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
