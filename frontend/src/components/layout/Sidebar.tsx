import { NavLink } from 'react-router-dom'

interface SidebarProps {
  isOpen: boolean
  onClose: () => void
}

interface NavItem {
  label: string
  to: string
}

interface ComingSoonItem {
  label: string
}

const NAV_ITEMS: NavItem[] = [
  { label: 'Home', to: '/' },
  { label: 'Code Autopsy', to: '/dashboard' },
  { label: 'AI Recovery', to: '/recovery' },
  { label: 'Software DNA', to: '/architecture' },
  { label: 'Verified Resurrection', to: '/resurrection' },
  { label: 'Resurrection Workshop', to: '/workshop' },
]

const COMING_SOON_ITEMS: ComingSoonItem[] = [
  { label: 'Documentation' },
]

export default function Sidebar({ isOpen, onClose }: SidebarProps) {
  return (
    <aside
      className={[
        'fixed inset-y-0 left-0 z-30 w-60 flex flex-col',
        'md:sticky md:top-0 md:h-screen md:z-auto md:flex md:shrink-0',
        isOpen ? 'flex' : 'hidden md:flex',
        'transition-transform duration-200',
      ].join(' ')}
      style={{ backgroundColor: 'var(--color-surface)', borderRight: '1px solid #2a2a3a' }}
    >
      {/* Logo / branding */}
      <div className="flex items-center justify-between px-5 py-4 border-b" style={{ borderColor: '#2a2a3a' }}>
        <span className="font-bold text-base tracking-tight" style={{ color: 'var(--color-accent)' }}>
          CodeNecromancer
        </span>
        {/* Close button — mobile only */}
        <button
          onClick={onClose}
          className="md:hidden p-1 rounded focus:outline-none focus:ring-2"
          style={{ color: 'var(--color-text)' }}
          aria-label="Close navigation menu"
        >
          <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
            <path d="M12 4.7L11.3 4 8 7.3 4.7 4 4 4.7 7.3 8 4 11.3l.7.7L8 8.7l3.3 3.3.7-.7L8.7 8z"/>
          </svg>
        </button>
      </div>

      {/* Navigation */}
      <nav aria-label="Main navigation" className="flex-1 overflow-y-auto px-3 py-4">
        {/* Active routes */}
        <ul role="list" className="space-y-1">
          {NAV_ITEMS.map(item => (
            <li key={item.to}>
              <NavLink
                to={item.to}
                end={item.to === '/'}
                onClick={onClose}
                className={({ isActive }) =>
                  [
                    'flex items-center gap-2 px-3 py-2 rounded-md text-sm font-medium transition-colors',
                    'focus:outline-none focus:ring-2',
                    isActive
                      ? 'text-white'
                      : 'hover:text-white',
                  ].join(' ')
                }
                style={({ isActive }) => ({
                  backgroundColor: isActive ? 'var(--color-accent)' : 'transparent',
                  color: isActive ? '#fff' : 'var(--color-text)',
                  opacity: isActive ? 1 : 0.75,
                })}
              >
                {item.label}
              </NavLink>
            </li>
          ))}
        </ul>

        {/* Coming soon section */}
        <div className="mt-6">
          <p className="px-3 mb-2 text-xs font-semibold uppercase tracking-widest" style={{ color: '#9d94af' }}>
            Coming Soon
          </p>
          <ul role="list" className="space-y-1">
            {COMING_SOON_ITEMS.map(item => (
              <li key={item.label}>
                <span
                  aria-disabled="true"
                  className="flex items-center gap-2 px-3 py-2 rounded-md text-sm cursor-not-allowed select-none"
                  style={{ color: '#9d94af' }}
                >
                  {item.label}
                  <span className="ml-auto text-xs px-1.5 py-0.5 rounded" style={{ backgroundColor: '#1e1e30', color: '#aaa0bb' }}>
                    Soon
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </nav>

      {/* Footer */}
      <div className="px-5 py-3 text-xs border-t" style={{ borderColor: '#2a2a3a', color: '#aaa0bb' }}>
        Phase 3C · Verified Resurrection
      </div>
    </aside>
  )
}
