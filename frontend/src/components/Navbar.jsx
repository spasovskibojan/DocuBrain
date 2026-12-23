import { Link, NavLink, useNavigate } from 'react-router-dom';
import { LogOut, LayoutDashboard, Upload, MessageSquare, Zap } from 'lucide-react';

const LINKS = [
  { to: '/dashboard', label: 'Library', Icon: LayoutDashboard },
  { to: '/workflows', label: 'AI Tools', Icon: Zap },
  { to: '/upload', label: 'Upload', Icon: Upload },
  { to: '/chat', label: 'AI Chat', Icon: MessageSquare },
];

export default function Navbar() {
  const navigate = useNavigate();
  const token = localStorage.getItem('token');

  const handleLogout = () => {
    localStorage.removeItem('token');
    navigate('/login');
  };

  return (
    <nav className="navbar navbar-dark py-3">
      <div className="container">
        <Link className="navbar-brand fw-bold fs-4 d-flex align-items-center gap-2" to="/">
          <img src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" width={32} height={32} />
          DocuBrain
        </Link>
        
        {token && (
          <div className="nav-links">
            {LINKS.map(({ to, label, Icon }) => (
              <NavLink key={to} to={to} className="nav-link">
                <Icon size={18} /> {label}
              </NavLink>
            ))}
            <button onClick={handleLogout} className="nav-link btn btn-link">
              <LogOut size={18} /> Logout
            </button>
          </div>
        )}
      </div>
    </nav>
  );
}
