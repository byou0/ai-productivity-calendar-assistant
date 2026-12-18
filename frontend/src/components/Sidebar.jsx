import Icon from './Icon'

export default function Sidebar({ page, onNavigate, items, account }) {
  const open = items.filter((item) => !item.archived_at && !item.completed_at)
  const links = [
    { id: 'overview', label: 'Overview', icon: 'overview' },
    { id: 'inbox', label: 'Thought Inbox', icon: 'inbox', count: open.filter((item) => item.section === 'inbox').length },
    { id: 'tasks', label: 'Tasks & notes', icon: 'tasks', count: open.length },
    { id: 'routines', label: 'Routines', icon: 'clock' },
    { id: 'calendar', label: 'Calendar', icon: 'calendar' },
    { id: 'chat', label: 'AI Chat', icon: 'chat' },
    { id: 'archive', label: 'Archive', icon: 'archive' },
  ]
  return <aside className="sidebar">
    <a className="brand" aria-label="Dehaze" href="#overview" onClick={() => onNavigate('overview')}>Dehaze</a>
    <div className="workspace-label">YOUR WORKSPACE</div>
    <nav id="workspace-navigation" aria-label="Main navigation">{links.map((link) => <button key={link.id} className={`nav-link ${page === link.id ? 'active' : ''}`} onClick={() => onNavigate(link.id)} disabled={link.soon} aria-label={link.label} title={link.label} aria-current={page === link.id ? 'page' : undefined}>
      <Icon name={link.icon} /><span>{link.label}</span>{link.soon ? <small>Soon</small> : link.count > 0 ? <span className="nav-count">{link.count}</span> : null}
    </button>)}<button className={`nav-link mobile-settings ${page === 'settings' ? 'active' : ''}`} onClick={() => onNavigate('settings')} aria-label="Settings" aria-current={page === 'settings' ? 'page' : undefined}><Icon name="settings" /><span>Settings</span></button></nav>
    <div className="sidebar-bottom">
      <button className={`nav-link ${page === 'settings' ? 'active' : ''}`} onClick={() => onNavigate('settings')} aria-current={page === 'settings' ? 'page' : undefined}><Icon name="settings" /><span>Settings</span></button>
      <div className="workspace-status"><span className="status-dot" /><div>{account ? 'Your account' : 'Personal workspace'}<small className="account-email">{account?.email || 'Tasks, notes, and plans.'}</small></div></div>
    </div>
  </aside>
}
