import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // GitHub Pages serves the demo from a subpath such as /DocuBrain/
  base: loadEnv(mode, '.', '').VITE_BASE_PATH || '/',
}))
