import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:5000',
      '/metadata': 'http://localhost:5000',
    },
  },
  build: {
    outDir: '../backend/static',
    emptyOutDir: true,
  },
})
