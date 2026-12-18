// Study-only tokens. Not imported by the application or production build.
export const directions = {
  editorial: { name: 'Calm Editorial', letter: 'A', description: 'Warm paper. Quiet structure. Room to think.',
    tokens: { canvas: '#f5f2e9', surface: '#fffdf7', ink: '#292e2a', muted: '#626258', line: '#d4d1c3', control: '#858779', accent: '#365b48', onAccent: '#ffffff', soft: '#e9ecdf', focus: '#87611e',
      body: 'Calibri, "Segoe UI", sans-serif', display: 'Georgia, "Times New Roman", serif', radius: '6px', row: '17px', panel: '430px' } },
  precision: { name: 'Precision Workspace', letter: 'B', description: 'Crisp hierarchy. Aligned information. Less friction.',
    tokens: { canvas: '#f1f4f8', surface: '#ffffff', ink: '#17243a', muted: '#506078', line: '#ccd4df', control: '#7e8da4', accent: '#244cc4', onAccent: '#ffffff', soft: '#e8eefc', focus: '#a44b00',
      body: '"Segoe UI", Arial, sans-serif', display: '"Segoe UI", Arial, sans-serif', radius: '5px', row: '12px', panel: '410px' } },
  ambient: { name: 'Ambient Intelligence', letter: 'C', description: 'A softer dusk. Clear signals. Thoughtful layers.',
    tokens: { canvas: '#19262e', surface: '#25343e', ink: '#f0f2ed', muted: '#bdc9cc', line: '#536772', control: '#82959f', accent: '#a2decb', onAccent: '#173b32', soft: '#314e50', focus: '#edc68e',
      body: '"Trebuchet MS", Arial, sans-serif', display: '"Trebuchet MS", Arial, sans-serif', radius: '20px', row: '18px', panel: '440px' } },
}

export function themeStyle(direction) {
  return Object.fromEntries(Object.entries(directions[direction].tokens).map(([name, value]) => [`--study-${name}`, value]))
}
