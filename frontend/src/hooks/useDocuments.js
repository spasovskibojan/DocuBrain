import { useCallback, useEffect, useState } from 'react';
import api from '../services/api';
import { errorMessage } from '../services/errors';

export default function useDocuments() {
  const [documents, setDocuments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const reload = useCallback(() => (
    api.get('/documents/')
      .then(res => {
        setDocuments(res.data.documents || []);
        setError('');
      })
      .catch(err => setError(errorMessage(err, 'Failed to load your documents.')))
      .finally(() => setLoading(false))
  ), []);

  useEffect(() => {
    reload();
  }, [reload]);

  return { documents, setDocuments, loading, error, reload };
}
