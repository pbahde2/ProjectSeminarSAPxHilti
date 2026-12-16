import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies the Python API (python -m repair_agent.server) on port 8000.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { outDir: 'dist', chunkSizeWarningLimit: 4000 },
})
