import { createRoot } from 'react-dom/client'
import { changeWorkspace } from '../src/auth/workspace.js'
import Study from './study.jsx'
import { installStudyClock } from './sample.js'

// Only the explicit study entry freezes time and uses isolated browser storage.
installStudyClock()
changeWorkspace('visual-study-only')
createRoot(document.getElementById('root')).render(<Study />)
