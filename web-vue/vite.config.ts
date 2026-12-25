import path from 'node:path'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const proxyTarget = process.env.VITE_DEV_API_TARGET || 'http://localhost:8000'

// Admin and the user portal are deliberately separate entries with separate
// credit/auth boundaries.  They are built in two passes instead of one
// Rollup multi-input build: a multi-input build hoists shared CSS (style +
// signal) ahead of admin-only nanocat-ui utilities, which reverses the
// original cascade (.fixed later than .lg:static ⇒ the desktop side rail
// covers the content).  Single-entry passes preserve main.ts import order.
// `npm run build` runs: --mode admin (emptyOutDir) then --mode user (append).
export default defineConfig(({ mode }) => {
  const userBuild = mode === 'user'
  return {
    plugins: [vue()],
    resolve: {
      alias: [{ find: '@', replacement: path.resolve(__dirname, './src') }],
      dedupe: ['vue', '@iconify/vue'],
    },
    build: {
      outDir: path.resolve(__dirname, 'dist'),
      emptyOutDir: !userBuild,
      rollupOptions: {
        input: path.resolve(__dirname, userBuild ? 'user/index.html' : 'index.html'),
      },
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/auth': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/version': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/images': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/image-thumbnails': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/v1': {
          target: proxyTarget,
          changeOrigin: true,
        },
      },
    },
  }
})
