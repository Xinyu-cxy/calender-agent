import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // 开发环境下把 /api 开头的请求代理到后端（8000 端口）。
      // 好处：浏览器视角下前后端同源，天然没有跨域问题；
      // 生产环境则由 Nginx 做同样的反向代理（见 docker 部署文档）。
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
