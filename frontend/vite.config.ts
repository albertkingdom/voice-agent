import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In Docker: BACKEND_URL=http://backend:8000, BACKEND_WS_URL=ws://backend:8000
// Locally:   defaults to localhost:8080
const backendHttp = process.env.BACKEND_URL ?? 'http://localhost:8080'
const backendWs = process.env.BACKEND_WS_URL ?? 'ws://localhost:8080'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/ws': { target: backendWs, ws: true, changeOrigin: true },
      '/api': { target: backendHttp, changeOrigin: true },
    },
  },
})
