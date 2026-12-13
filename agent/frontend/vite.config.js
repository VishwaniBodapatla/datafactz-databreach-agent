import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // the browser asks localhost:5173/api/..., Vite passes it on to FastAPI on port 8000
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})