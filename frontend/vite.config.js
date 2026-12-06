import react from '@vitejs/plugin-react'
import process from 'node:process'
import { defineConfig, loadEnv } from 'vite'
import { validateVercelEnvironment } from './deployment-config.js'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  if (process.env.VERCEL === '1') validateVercelEnvironment(loadEnv(mode, process.cwd(), 'VITE_'))
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
      },
    },
  }
})
