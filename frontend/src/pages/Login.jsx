import { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import api from '../services/api';
import { errorMessage } from '../services/errors';

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true';
const WAKE_POLL_INTERVAL_MS = 3000;
const WAKE_MAX_ATTEMPTS = 40;
// A running server answers sooner, so the message about starting it would only flash
const SHOW_STARTING_AFTER_MS = 1500;
const REPO_URL = 'https://github.com/spasovskibojan/DocuBrain';

// The free host stops the server when idle, so the first visit waits for it to start
function useServerReady() {
  const [status, setStatus] = useState('checking');
  const [retryKey, setRetryKey] = useState(0);
  const [isSlow, setIsSlow] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timerId = null;

    const poll = async (attempt) => {
      try {
        await api.get('/health/ready');
        if (!cancelled) setStatus('ready');
      } catch (err) {
        if (cancelled) return;
        const httpStatus = err.response?.status;
        // 404/403/401 mean the host or endpoint is misconfigured/disabled, not waking up
        if ((httpStatus && httpStatus < 500) || attempt >= WAKE_MAX_ATTEMPTS) {
          setStatus('unavailable');
          return;
        }
        timerId = setTimeout(() => poll(attempt + 1), WAKE_POLL_INTERVAL_MS);
      }
    };

    poll(1);
    const slowTimer = setTimeout(() => setIsSlow(true), SHOW_STARTING_AFTER_MS);
    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
      if (timerId) clearTimeout(timerId);
    };
  }, [retryKey]);

  const retry = () => {
    setStatus('checking');
    setRetryKey((k) => k + 1);
  };

  return { status, isStarting: status === 'checking' && isSlow, retry };
}

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const { status: serverStatus, isStarting, retry: retryServer } = useServerReady();
  const [sessionExpired] = useState(() => sessionStorage.getItem('sessionExpired') === 'true');
  const serverReady = serverStatus === 'ready';

  useEffect(() => {
    sessionStorage.removeItem('sessionExpired');
  }, []);

  const handleLogin = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    
    try {
      const response = await api.post('/auth/login', {
        email: email,
        password: password
      });
      
      localStorage.setItem('token', response.data.access_token);
      navigate('/dashboard', { replace: true });
    } catch (err) {
      setError(errorMessage(err, 'Failed to login'));
    } finally {
      setLoading(false);
    }
  };

  const handleDemo = async () => {
    setLoading(true);
    setError('');

    try {
      const response = await api.post('/auth/demo');
      localStorage.setItem('token', response.data.access_token);
      navigate('/chat', { replace: true });
    } catch (err) {
      setError(errorMessage(err, 'Failed to start the demo'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="container d-flex justify-content-center align-items-center" style={{minHeight: '80vh'}}>
      <div className="glass-card p-4 p-md-5" style={{width: '100%', maxWidth: '400px'}}>
        <div className="text-center mb-4">
          <h2 className="fw-bold mb-1">{DEMO_MODE ? 'Ask your documents' : 'Welcome Back'}</h2>
          <p className="text-secondary mb-0">
            {DEMO_MODE
              ? 'DocuBrain answers questions about contracts, invoices and reports, and shows the passage behind every answer.'
              : 'Sign in to your DocuBrain account'}
          </p>
          {DEMO_MODE && <a className="small" href={REPO_URL} target="_blank" rel="noopener noreferrer">View the code on GitHub</a>}
        </div>
        
        {sessionExpired && (
          <div className="alert alert-info py-2 small">
            {DEMO_MODE ? 'Your demo workspace has expired. Start a new one below.' : 'Your session has expired. Please sign in again.'}
          </div>
        )}
        {isStarting && (
          <div className="alert alert-info py-2 small">
            {DEMO_MODE
              ? 'Starting the server. Free hosting sleeps when idle, so this can take up to a minute.'
              : 'Waiting for the server to start.'}
          </div>
        )}
        {serverStatus === 'unavailable' && (
          <div className="alert alert-warning py-2 small d-flex justify-content-between align-items-center gap-2">
            <span>The {DEMO_MODE && 'demo '}server is currently unavailable.</span>
            <button type="button" className="btn btn-sm btn-outline-dark py-0" onClick={retryServer}>
              Retry
            </button>
          </div>
        )}
        {error && <div className="alert alert-danger py-2">{error}</div>}

        {DEMO_MODE && (
          <>
            <button type="button" className="btn btn-primary w-100 py-2 mb-2" onClick={handleDemo} disabled={loading || !serverReady}>
              {loading ? 'Preparing your demo...' : 'Try the demo'}
            </button>
            <p className="text-secondary small text-center mb-4">
              No sign-up. Opens a private workspace with sample documents that expires after 24 hours. Text is processed by external AI services, so please do not upload confidential files.
            </p>
          </>
        )}
        
        <form onSubmit={handleLogin}>
          <div className="mb-3">
            <label className="form-label text-secondary small" htmlFor="email">Email address</label>
            <input 
              id="email"
              type="email" 
              className="form-control" 
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required 
            />
          </div>
          <div className="mb-4">
            <label className="form-label text-secondary small" htmlFor="password">Password</label>
            <input 
              id="password"
              type="password" 
              className="form-control" 
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required 
            />
          </div>
          <button type="submit" className="btn btn-primary w-100 py-2 mb-3" disabled={loading}>
            {loading ? 'Authenticating...' : 'Sign In'}
          </button>
          
          {!DEMO_MODE && (
            <div className="text-center">
              <p className="text-secondary small mb-0">
                Don't have an account? <Link to="/register" className="text-accent text-decoration-none">Create one</Link>
              </p>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
