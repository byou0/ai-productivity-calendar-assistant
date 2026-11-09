import Icon from './Icon'

export default function Sidebar({ page, onNavigate, items }) {
  const open = items.filter((item) => !item.archived_at && !item.completed_at)
  const links = [
    { id: 'overview', label: 'Overview', icon: 'overview' },
    { id: 'inbox', label: 'Thought Inbox', icon: 'inbox', count: open.filter((item) => item.section === 'inbox').length },
    { id: 'tasks', label: 'Tasks', icon: 'tasks', count: open.filter((item) => item.type === 'task').length },
    { id: 'calendar', label: 'Calendar', icon: 'calendar' },
    { id: 'chat', label: 'AI Chat', icon: 'chat', soon: true },
    { id: 'archive', label: 'Archive', icon: 'archive' },
  ]
  return <aside className="sidebar">
    <a className="brand" href="#overview" onClick={() => onNavigate('overview')}>Dehaze</a>
    <div className="workspace-label">YOUR WORKSPACE</div>
    <nav aria-label="Main navigation">{links.map((link) => <button key={link.id} className={`nav-link ${page === link.id ? 'active' : ''}`} onClick={() => onNavigate(link.id)} disabled={link.soon} aria-current={page === link.id ? 'page' : undefined}>
      <Icon name={link.icon} /><span>{link.label}</span>{link.soon ? <small>Soon</small> : link.count > 0 ? <span className="nav-count">{link.count}</span> : null}
    </button>)}</nav>
    <div className="sidebar-bottom">
      <button className="nav-link" disabled><Icon name="settings" /><span>Settings</span><small>Soon</small></button>
      <div className="workspace-status"><span className="status-dot" /><div>Personal workspace<small>Tasks, notes, and plans.</small></div></div>
    </div>
  </aside>
}
