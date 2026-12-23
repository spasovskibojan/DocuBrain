export default function DocumentSelect({ label, documents, loading, error, value, onChange }) {
  const placeholder = loading ? 'Loading...' : 'Select a document...';

  return (
    <label className="form-label text-secondary small w-100 mb-3">
      {label}
      <select className="form-select mt-1" value={value} onChange={e => onChange(e.target.value)} required>
        <option value="" disabled>{error ? 'Documents could not be loaded' : placeholder}</option>
        {documents.map(doc => <option key={doc.id} value={doc.id}>{doc.filename}</option>)}
      </select>
    </label>
  );
}
