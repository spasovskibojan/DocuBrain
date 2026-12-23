export default function DocumentSelect({ label, documents, loading, error, value, onChange, disabled }) {
  const isEmpty = !loading && !error && documents.length === 0;

  let placeholder = 'Select a document...';
  if (loading) placeholder = 'Loading...';
  if (error) placeholder = 'Documents could not be loaded';
  if (isEmpty) placeholder = 'No documents yet, please upload one first';

  return (
    <label className="form-label text-secondary small w-100 mb-3">
      {label}
      <select className="form-select mt-1" value={value} onChange={e => onChange(e.target.value)} disabled={disabled} required>
        <option value="" disabled>{placeholder}</option>
        {documents.map(doc => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}
      </select>
    </label>
  );
}
