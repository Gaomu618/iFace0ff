import axios, { AxiosError, InternalAxiosRequestConfig } from 'axios';
import { ElMessage } from 'element-plus';
import { useAuthStore } from '@/store/modules/auth';

const service = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL,
  timeout: 120000,
  headers: {
    'Content-Type': 'application/json;charset=utf-8',
  },
  // Sprint 1：携带 httpOnly cookie
  withCredentials: true,
});

// 防止多个 401 同时触发 refresh
let isRefreshing = false;
let pendingQueue: Array<(ok: boolean) => void> = [];

const processQueue = (ok: boolean) => {
  pendingQueue.forEach((cb) => cb(ok));
  pendingQueue = [];
};

// 请求拦截器：不再从 localStorage 取 token；cookie 由浏览器自动带。
service.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => config,
  (error: AxiosError) => {
    ElMessage.error('请求配置错误');
    return Promise.reject(error);
  },
);

// 响应拦截器：401 走 refresh，refresh 失败再登出
service.interceptors.response.use(
  (response) => response.data,
  async (error: AxiosError) => {
    const original = error.config as InternalAxiosRequestConfig & { _retried?: boolean };
    const status = error.response?.status;

    if (status === 401 && original && !original._retried
        && !original.url?.includes('/token/refresh/')
        && !original.url?.includes('/auth/login/')
        && !original.url?.includes('/auth/register/')
        && !original.url?.includes('/auth/send-code/')) {
      if (isRefreshing) {
        // 另一个请求正在刷新，等它完成
        return new Promise((resolve, reject) => {
          pendingQueue.push((ok) => {
            if (ok) {
              original._retried = true;
              resolve(service(original));
            } else {
              reject(error);
            }
          });
        });
      }
      isRefreshing = true;
      try {
        await service.post('/auth/token/refresh/');
        isRefreshing = false;
        processQueue(true);
        original._retried = true;
        return service(original);
      } catch (refreshErr) {
        isRefreshing = false;
        processQueue(false);
        try { useAuthStore().clearAuth(); } catch { /* ignore */ }
        ElMessage.error('登录已过期，请重新登录');
        // 跳转到登录页
        const router = (await import('@/router')).default;
        const cur = router.currentRoute.value;
        if (cur.name !== 'Login') {
          router.push({ name: 'Login', query: { redirect: cur.fullPath } });
        }
        return Promise.reject(refreshErr);
      }
    }

    let message = '';
    switch (status) {
      case 403: message = '您没有权限访问此资源'; break;
      case 404: message = '请求的资源不存在'; break;
      case 500: message = '服务器内部错误'; break;
      default:
        if (error.code === 'ECONNABORTED' && error.message.includes('timeout')) {
          message = '请求超时，AI 可能正在深度思考，请稍后在历史记录中查看报告。';
        } else {
          message = '网络连接异常';
        }
    }
    if (error.response?.data) {
      const responseData = error.response.data as any;
      message = responseData.detail || responseData.error || message;
    }
    if (status !== 401) {
      ElMessage.error(message);
    }
    return Promise.reject(error);
  },
);

export default service;
