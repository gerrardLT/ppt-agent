import { Link, useLocation } from 'react-router-dom'

export function TopNav() {
  const location = useLocation()

  const isActive = (path: string) => location.pathname === path

  return (
    <nav className="h-16 bg-canvas border-b border-hairline-soft sticky top-0 z-50">
      <div className="max-w-[1200px] mx-auto px-6 h-full flex items-center justify-between">
        {/* Logo */}
        <Link to="/" className="flex items-center gap-2">
          <svg className="w-7 h-7" viewBox="0 0 32 32" fill="none">
            <rect width="32" height="32" rx="6" fill="#cc785c"/>
            <path d="M8 22V10h3l5 8 5-8h3v12h-3V15l-4 6h-2l-4-6v7H8z" fill="#fff"/>
          </svg>
          <span className="font-display text-xl font-medium text-ink">PPT Agent</span>
        </Link>

        {/* Navigation Links */}
        <div className="flex items-center gap-6">
          <Link
            to="/"
            className={`text-sm font-medium transition-colors ${isActive('/') ? 'text-ink' : 'text-muted hover:text-ink'}`}
          >
            首页
          </Link>
          <Link
            to="/projects"
            className={`text-sm font-medium transition-colors ${isActive('/projects') ? 'text-ink' : 'text-muted hover:text-ink'}`}
          >
            项目列表
          </Link>
        </div>
      </div>
    </nav>
  )
}
