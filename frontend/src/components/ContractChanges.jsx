const IMPACT_CLASSES = {
  high: 'bg-danger-subtle text-danger-emphasis',
  medium: 'bg-warning-subtle text-warning-emphasis',
  low: 'bg-secondary-subtle text-secondary-emphasis',
};

function changeTitle({ old, new: updated }) {
  const { number, section } = updated || old;
  const isRenumbered = old && updated && old.number !== updated.number;
  const label = isRenumbered ? `${old.number} → ${number}` : number;
  return [label, section].filter(Boolean).join(' ') || 'Text without a clause number';
}

function ClauseText({ label, clause, changedClass }) {
  return (
    <div className="col-lg-6">
      <div className="text-secondary small mb-1">{label}{clause && `, page ${clause.page}`}</div>
      <div className="clause-text">
        {clause
          ? clause.segments.map((segment, index) => (
              <span key={index}>
                {index > 0 && ' '}
                {segment.changed ? <mark className={changedClass}>{segment.text}</mark> : segment.text}
              </span>
            ))
          : <span className="text-secondary fst-italic">Not in this version</span>}
      </div>
    </div>
  );
}

export default function ContractChanges({ result, oldName, newName }) {
  const { changes, unchanged_count: unchangedCount, renumbered_count: renumberedCount, notice } = result;

  return (
    <>
      <p className="mb-3">
        <strong>{changes.length === 1 ? '1 change' : `${changes.length} changes`}</strong>, {unchangedCount} parts unchanged
        {renumberedCount > 0 && ` (${renumberedCount} only got a new number)`}.
      </p>
      {notice && <div className="alert alert-warning py-2 small">{notice}</div>}
      <div className="d-flex flex-column gap-3">
        {changes.map((change, index) => (
          <div key={index} className="contract-change border rounded p-3">
            <div className="d-flex flex-wrap align-items-center gap-2 mb-2">
              <h6 className="fw-bold mb-0">{changeTitle(change)}</h6>
              {!change.old && <span className="badge bg-success-subtle text-success-emphasis">Added</span>}
              {!change.new && <span className="badge bg-danger-subtle text-danger-emphasis">Removed</span>}
              {change.impact && <span className={`badge ${IMPACT_CLASSES[change.impact]}`}>{change.impact} impact</span>}
              {change.favors && change.favors.toLowerCase() !== 'neither' && (
                <span className="badge bg-primary-subtle text-primary-emphasis">Favors {change.favors}</span>
              )}
            </div>
            {change.explanation && <p className="mb-2">{change.explanation}</p>}
            <div className="row g-3">
              <ClauseText label={oldName} clause={change.old} changedClass="text-removed" />
              <ClauseText label={newName} clause={change.new} changedClass="text-added" />
            </div>
          </div>
        ))}
      </div>
    </>
  );
}
