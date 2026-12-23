import { useState, useRef } from 'react';
import { FileSpreadsheet, Download, Upload as UploadIcon, Loader2 } from 'lucide-react';
import DocumentSelect from '../components/DocumentSelect';
import useDocuments from '../hooks/useDocuments';
import api from '../services/api';
import { errorMessage } from '../services/errors';
import { pdfProblem, uploadPdf } from '../services/upload';

// Spreadsheet programs run cells that start with these characters as formulas
const FORMULA_START = /^\s*[=+\-@]/;

function csvCell(value) {
  const text = String(value || 'N/A');
  const safe = FORMULA_START.test(text) ? `'${text}` : text;
  return `"${safe.replaceAll('"', '""')}"`;
}

// Without this mark Excel reads the file as ANSI and breaks Cyrillic letters and the euro sign
const UTF8_BOM = '\uFEFF';

export default function Extractor() {
  const { documents, loading, error: documentsError, reload } = useDocuments();
  const [selectedDocId, setSelectedDocId] = useState('');
  const [extracting, setExtracting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState('');
  const fileInputRef = useRef(null);

  const selectDocument = (id) => {
    setSelectedDocId(id);
    setResults(null);
    setError('');
  };

  const handleExtract = async (e) => {
    e.preventDefault();
    if (!selectedDocId) return;

    setExtracting(true);
    setError('');
    setResults(null);

    try {
      const response = await api.post(`/workflows/extract-invoice?document_id=${selectedDocId}`);
      const isInvoice = response.data.total_amount || response.data.invoice_date;
      if (isInvoice) {
        setResults(response.data);
      } else {
        setError('No invoice data found. This document does not look like an invoice, so please select another one.');
      }
    } catch (err) {
      setError(errorMessage(err, 'Failed to extract data.'));
    } finally {
      setExtracting(false);
    }
  };

  const handleQuickUpload = async (e) => {
    const file = e.target.files[0];
    const problem = pdfProblem(file);
    if (problem) {
      setError(problem);
      return;
    }

    setUploading(true);
    setError('');
    
    try {
      const uploaded = await uploadPdf(file);
      await reload();
      selectDocument(uploaded.id);
    } catch (err) {
      setError(errorMessage(err, 'Failed to upload document'));
    } finally {
      setUploading(false);
      // Reset input so they can upload the same file again if needed
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const downloadCSV = () => {
    if (!results) return;
    const headers = ['Vendor Name', 'Invoice Date', 'Total Amount', 'Tax Amount'];
    const row = [results.vendor_name, results.invoice_date, results.total_amount, results.tax_amount];
    const csv = [headers, row].map(cells => cells.map(csvCell).join(',')).join('\n');

    const url = URL.createObjectURL(new Blob([UTF8_BOM + csv], { type: 'text/csv;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'extracted_invoice_data.csv';
    link.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="container py-4">
      <div className="mb-4">
        <h2 className="fw-bold mb-1 d-flex align-items-center gap-2">
          <FileSpreadsheet className="text-success" size={28} /> Invoice Extractor
        </h2>
        <p className="text-secondary">Automatically pull structured data from your uploaded invoices.</p>
      </div>

      <div className="row g-4">
        <div className="col-md-5">
          <div className="glass-card p-4">
            <h5 className="fw-bold mb-4">1. Select an Invoice</h5>
            
            <form onSubmit={handleExtract}>
              <div className="mb-4">
                {!loading && !documentsError && documents.length === 0 ? (
                  <div className="alert alert-warning py-2 small mb-2">
                    Your library is empty. Please upload an invoice to extract data.
                  </div>
                ) : (
                  <DocumentSelect
                    label="Document from Library"
                    documents={documents}
                    loading={loading}
                    error={documentsError}
                    value={selectedDocId}
                    onChange={selectDocument}
                    disabled={extracting}
                  />
                )}
                
                <input 
                  type="file" 
                  ref={fileInputRef} 
                  onChange={handleQuickUpload} 
                  accept="application/pdf" 
                  className="d-none" 
                />
                
                <div className="text-end">
                  <button 
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="btn btn-link text-decoration-none small p-0 d-flex align-items-center justify-content-end gap-1 ms-auto"
                    disabled={uploading || extracting}
                  >
                    {uploading ? (
                      <><Loader2 size={14} className="spin" /> Uploading & Processing...</>
                    ) : (
                      <><UploadIcon size={14} /> Upload a new document</>
                    )}
                  </button>
                </div>
              </div>
              
              <button 
                type="submit" 
                className="btn btn-success w-100 py-2 d-flex align-items-center justify-content-center gap-2"
                disabled={!selectedDocId || extracting || uploading}
              >
                {extracting ? (
                  <><div className="spinner-border spinner-border-sm text-light"></div> Reading document...</>
                ) : (
                  <><FileSpreadsheet size={18} /> Extract Data</>
                )}
              </button>
            </form>
            
            {(error || documentsError) && <div className="alert alert-danger mt-3 py-2 small">{error || documentsError}</div>}
          </div>
        </div>

        <div className="col-md-7">
          <div className="glass-card p-4 h-100 d-flex flex-column">
            <div className="d-flex justify-content-between align-items-center mb-4">
              <h5 className="fw-bold mb-0">2. Extracted Data</h5>
              {results && (
                <button onClick={downloadCSV} className="btn btn-sm btn-outline-success d-flex align-items-center gap-1">
                  <Download size={14} /> Download CSV
                </button>
              )}
            </div>

            {results ? (
              <div className="bg-light rounded p-3 flex-grow-1">
                <table className="table table-borderless mb-0">
                  <tbody>
                    <tr>
                      <td className="text-secondary w-50 pb-3">Vendor Name:</td>
                      <td className="fw-bold pb-3">{results.vendor_name || <span className="text-muted fst-italic">Not found</span>}</td>
                    </tr>
                    <tr>
                      <td className="text-secondary pb-3">Invoice Date:</td>
                      <td className="fw-bold pb-3">{results.invoice_date || <span className="text-muted fst-italic">Not found</span>}</td>
                    </tr>
                    <tr>
                      <td className="text-secondary pb-3">Total Amount:</td>
                      <td className="fw-bold text-success pb-3">{results.total_amount || <span className="text-muted fst-italic">Not found</span>}</td>
                    </tr>
                    <tr>
                      <td className="text-secondary pb-0">Tax / VAT:</td>
                      <td className="fw-bold pb-0">{results.tax_amount || <span className="text-muted fst-italic">Not found</span>}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="d-flex align-items-center justify-content-center h-100 bg-light rounded text-secondary border border-dashed" style={{minHeight: '200px'}}>
                {extracting ? 'AI is analyzing the invoice...' : 'Waiting for extraction...'}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
