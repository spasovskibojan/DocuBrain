import { useState } from 'react';
import { Link } from 'react-router-dom';
import { FileText, Loader2, Plus, Trash2 } from 'lucide-react';
import useDocuments from '../hooks/useDocuments';
import api from '../services/api';
import { errorMessage } from '../services/errors';

export default function Dashboard() {
  const { documents, setDocuments, loading, error, reload } = useDocuments();
  const [deletingId, setDeletingId] = useState(null);

  const handleDelete = async (docId) => {
    if (!window.confirm("Are you sure you want to delete this document?")) return;
    setDeletingId(docId);
    try {
      await api.delete(`/documents/${docId}`);
    } catch (err) {
      const alreadyDeleted = err.response?.status === 404;
      if (!alreadyDeleted) {
        alert(errorMessage(err, 'Failed to delete document'));
        return;
      }
    } finally {
      setDeletingId(null);
    }
    setDocuments(prev => prev.filter(doc => doc.id !== docId));
  };

  const formatDate = (dateString) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      year: 'numeric', month: 'short', day: 'numeric'
    });
  };

  if (loading) {
    return <div className="text-center mt-5"><div className="spinner-border text-primary" role="status" aria-label="Loading"></div></div>;
  }

  return (
    <div className="container py-4">
      <div className="d-flex flex-wrap justify-content-between align-items-center gap-3 mb-5">
        <div>
          <h2 className="fw-bold mb-1">Document Library</h2>
          <p className="text-secondary mb-0">Manage and chat with your files</p>
        </div>
        <Link to="/upload" className="btn btn-primary d-flex align-items-center gap-2">
          <Plus size={20} /> Upload PDF
        </Link>
      </div>

      {error ? (
        <div className="alert alert-danger d-flex justify-content-between align-items-center">
          {error}
          <button type="button" className="btn btn-sm btn-outline-danger" onClick={reload}>Retry</button>
        </div>
      ) : documents.length === 0 ? (
        <div className="glass-card text-center py-5">
          <FileText size={48} className="text-secondary mb-3 opacity-50" />
          <h5>No documents yet</h5>
          <p className="text-secondary mb-4">Upload your first PDF to start chatting with it.</p>
          <Link to="/upload" className="btn btn-outline-primary">Upload Document</Link>
        </div>
      ) : (
        <div className="row g-4">
          {documents.map(doc => (
            <div key={doc.id} className="col-md-4 col-lg-3">
              <div className="glass-card h-100 p-4 transition-transform hover-scale">
                <div className="d-flex justify-content-between align-items-start mb-3">
                  <div className="bg-primary bg-opacity-10 p-2 rounded-3 text-primary">
                    <FileText size={24} />
                  </div>
                  <button 
                    onClick={() => handleDelete(doc.id)} 
                    className="btn btn-sm btn-link text-danger p-0"
                    title="Delete document"
                    aria-label={`Delete ${doc.filename}`}
                    disabled={deletingId !== null}
                  >
                    {deletingId === doc.id ? <Loader2 size={18} className="spin" /> : <Trash2 size={18} />}
                  </button>
                </div>
                <h6 className="fw-bold text-truncate mb-1" title={doc.filename}>{doc.filename}</h6>
                {!doc.is_processed && (
                  <div className="small text-danger mt-2">Not ready yet. If this stays, delete it and upload it again.</div>
                )}
                <div className="d-flex justify-content-between text-secondary small mt-3">
                  <span>{Math.max(1, Math.round(doc.file_size_bytes / 1024))} KB</span>
                  <span>{formatDate(doc.uploaded_at)}</span>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
