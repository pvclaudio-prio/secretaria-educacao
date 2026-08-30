import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  build: { outDir: 'dist', sourcemap: false, chunkSizeWarningLimit: 1200 },
  server: {
    port: 5173,
    // Em desenvolvimento o Vite encaminha /api para o FastAPI; em produção o
    // próprio backend serve o build, e o proxy deixa de existir.
    proxy: { '/api': { target: 'http://localhost:8060', changeOrigin: true } },
  },
})
