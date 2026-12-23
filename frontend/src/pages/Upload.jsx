import { useState, useRef, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Upload as UploadIcon, FileText, CheckCircle } from 'lucide-react';
import { errorMessage } from '../services/errors';
import { MAX_FILE_SIZE_MB, pdfProblem, uploadPdf } from '../services/upload';

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true';
const REDIRECT_AFTER_MS = 2000;

export default function Upload() {
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState(false);
  const fileInputRef = useRef(null);
  const navigate = useNavigate();

  useEffect(() => {
    if (!success) return;
    const redirectTimer = setTimeout(() => navigate('/dashboard'), REDIRECT_AFTER_MS);
    return () => clearTimeout(redirectTimer);
  }, [success, navigate]);

  const handleFileSelect = (e) => {
    const selectedFile = e.target.files[0];
    if (!selectedFile) return;
    const problem = pdfProblem(selectedFile);
    setError(problem);
    setFile(problem ? null : selectedFile);
  };

  const handleUpload = async () => {
    if (!file) return;
    setLoading(true);
    setError('');
    
    try {
      await uploadPdf(file);
      setSuccess(true);
    } catch (err) {
      setError(errorMessage(err, 'Failed to upload document'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="container py-4 d-flex justify-content-center">
      <div className="glass-card p-4 p-md-5 text-center" style={{width: '100%', maxWidth: '600px', marginTop: '5vh'}}>
        <h2 className="fw-bold mb-1">Upload Document</h2>
        <p className="text-secondary mb-5">Add a PDF to ask questions about. Scanned pages are not supported.</p>

        {success ? (
          <div className="py-5">
            <CheckCircle size={64} className="text-success mb-3" />
            <h4 className="text-success">Upload Complete!</h4>
            <p className="text-secondary">The document is ready for questions. Redirecting...</p>
          </div>
        ) : (
          <>
            <input 
              type="file" 
              ref={fileInputRef} 
              onChange={handleFileSelect} 
              accept="application/pdf" 
              className="d-none" 
            />
            
            <button
              type="button"
              className="upload-area border border-2 border-dashed rounded-4 p-5 mb-4"
              onClick={() => fileInputRef.current.click()}
              disabled={loading}
            >
              {file ? (
                <>
                  <FileText size={48} className="text-primary mb-3" />
                  <h5>{file.name}</h5>
                  <p className="text-secondary small mb-0">{(file.size / 1024 / 1024).toFixed(2)} MB</p>
                </>
              ) : (
                <>
                  <UploadIcon size={48} className="text-secondary mb-3 opacity-50" />
                  <h5>Click to select PDF</h5>
                  <p className="text-secondary small mb-0">Max file size {MAX_FILE_SIZE_MB}MB</p>
                </>
              )}
            </button>

            {DEMO_MODE && (
              <p className="text-secondary small">
                This is a public demo that uses external AI services. Please do not upload confidential files.
              </p>
            )}
            {error && <div className="alert alert-danger py-2">{error}</div>}

            <button 
              className="btn btn-primary w-100 py-3 d-flex align-items-center justify-content-center gap-2"
              disabled={!file || loading}
              onClick={handleUpload}
            >
              {loading ? (
                <><div className="spinner-border spinner-border-sm"></div> Reading the document...</>
              ) : (
                <><UploadIcon size={20} /> Process Document</>
              )}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
