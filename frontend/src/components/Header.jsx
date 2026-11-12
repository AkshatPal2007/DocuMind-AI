import { Link } from 'react-router-dom';
import { useAuth } from '../contexts/useAuth';

export default function Header() {
  const { user, signOut } = useAuth();

  return (
    <header className="flex justify-between items-center h-14 px-4 w-full bg-base border-b border-border z-50">
      <div className="flex items-center gap-4">
        <div className="text-lg font-black tracking-tighter text-text-primary flex items-center gap-2">
          <span className="material-symbols-outlined text-accent" style={{ fontVariationSettings: "'FILL' 1" }}>terminal</span>
          DocuMind AI
        </div>
      </div>

      {/* Right Actions */}
      <div className="flex items-center gap-4">
        <nav aria-label="Workspace" className="flex items-center gap-3 md:hidden text-text-secondary">
          <Link to="/dashboard" aria-label="Upload a document" className="material-symbols-outlined text-[20px]">upload</Link>
          <Link to="/dashboard/chat" aria-label="Chat" className="material-symbols-outlined text-[20px]">chat</Link>
        </nav>
        <div className="flex items-center gap-2 ml-2 border-l border-border pl-4">
          <span className="text-text-secondary text-[12px] hidden sm:block">{user?.email}</span>
          <button 
            onClick={() => signOut()}
            className="text-text-muted hover:bg-surface-raised hover:text-red transition-colors p-1.5 flex items-center gap-1"
            title="Sign out"
          >
            <span className="material-symbols-outlined text-[20px]">logout</span>
          </button>
        </div>
      </div>
    </header>
  );
}
