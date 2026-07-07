// src/main.ts

import { createApp } from 'vue'

// 1. 引入 Element Plus
import ElementPlus from 'element-plus'
// 2. 引入 Element Plus 的样式文件
import 'element-plus/dist/index.css'

import App from './App.vue'
import router from './router' // 引入 router
import pinia from './store'   // 引入 pinia
import { useAuthStore } from './store/modules/auth'
import { vSanitizeHtml } from './directives/sanitize-html'
import './assets/styles/main.css'
import './assets/styles/global.css'

// 创建 Vue 应用实例
const app = createApp(App)

// 3. 全局注册所有插件
app.use(ElementPlus)
app.use(router)
app.use(pinia)
// Sprint 1: 全局 v-sanitize-html 指令
app.directive('sanitize-html', vSanitizeHtml)

// Sprint 1: 启动时尝试用 cookie 恢复登录态
useAuthStore()
  .bootstrap()
  .catch(() => { /* 未登录是正常路径 */ })
  .finally(() => {
    app.mount('#app')
  })

