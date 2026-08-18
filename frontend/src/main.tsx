import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './theme.css'
import { initTheme } from './ui/theme'
import App from './App.tsx'

initTheme() // apply the saved light/dark choice before first paint (avoids a flash of the wrong theme)

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
