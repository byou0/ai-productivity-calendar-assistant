import './SettingSwitch.css'

export default function SettingSwitch({ label, checked, onChange, disabled = false, descriptionId }) {
  return <button type="button" className="setting-switch" role="switch"
    aria-label={label} aria-checked={Boolean(checked)} aria-describedby={descriptionId}
    disabled={disabled} onClick={()=>onChange(!checked)}>
    <span className="setting-switch-label">{label}</span>
    <span className="setting-switch-state" aria-hidden="true">{checked ? 'On' : 'Off'}</span>
    <span className="setting-switch-track" aria-hidden="true"><span className="setting-switch-thumb" /></span>
  </button>
}
