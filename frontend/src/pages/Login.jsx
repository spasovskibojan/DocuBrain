import { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import api from '../services/api';

const DEMO_MODE = import.meta.env.VITE_DEMO_MODE === 'true';
const WAKE_POLL_INTERVAL_MS = 3000;
const WAKE_MAX_ATTEMPTS = 40;

function errorMessage(err, fallback) {
  const detail = err.response?.data?.detail;
  // If FastAPI returns a Pydantic validation error (array of objects), stringify it
  if (Array.isArray(detail)) return detail.map(e => e.msg).join(', ');
  return detail || fallback;
}

// The free host stops the server when idle, so the first visit waits for it to start
function useServerReady() {
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const poll = async (attempt) => {
      try {
        await api.get('/health/ready');
        if (!cancelled) setReady(true);
      } catch {
        if (!cancelled && attempt < WAKE_MAX_ATTEMPTS) {
          setTimeout(() => poll(attempt + 1), WAKE_POLL_INTERVAL_MS);
        }
      }
    };
    poll(1);
    return () => { cancelled = true; };
  }, []);

  return ready;
}

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const serverReady = useServerReady();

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
      navigate('/dashboard');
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
      navigate('/dashboard');
    } catch (err) {
      setError(errorMessage(err, 'Failed to start the demo'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="container d-flex justify-content-center align-items-center" style={{minHeight: '80vh'}}>
      <div className="glass-card p-5" style={{width: '100%', maxWidth: '400px'}}>
        <div className="text-center mb-4">
          <h2 className="fw-bold mb-1">Welcome Back</h2>
          <p className="text-secondary">Sign in to your DocuBrain account</p>
        </div>
        
        {!serverReady && (
          <div className="alert alert-info py-2 small">
            Starting the server. Free hosting sleeps when idle, so this can take up to a minute.
          </div>
        )}
        {error && <div className="alert alert-danger py-2">{error}</div>}

        {DEMO_MODE && (
          <>
            <button type="button" className="btn btn-primary w-100 py-2 mb-2" onClick={handleDemo} disabled={loading || !serverReady}>
              {loading ? 'Preparing your demo...' : 'Try the demo'}
            </button>
            <p className="text-secondary small text-center mb-4">
              Opens a private workspace with sample contracts, invoices and a report. It is deleted after 24 hours.
            </p>
          </>
        )}
        
        <form onSubmit={handleLogin}>
          <div className="mb-3">
            <label className="form-label text-secondary small">Email address</label>
            <input 
              type="email" 
              className="form-control" 
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required 
            />
          </div>
          <div className="mb-4">
            <label className="form-label text-secondary small">Password</label>
            <input 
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
