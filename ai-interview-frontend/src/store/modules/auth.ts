import { defineStore } from 'pinia';
import router from '@/router';
import { getUserProfileApi, type UserProfile } from '@/api/modules/user';
import { loginApi, githubLoginApi, type LoginData, type GitHubLoginData } from '@/api/modules/auth';

/**
 * Sprint 1 安全加固：
 * - 不再把 JWT 存到 localStorage（XSS 一击必杀）。
 * - 凭证完全依赖后端下发的 httpOnly cookie（axios 走 withCredentials 自动携带）。
 * - `isAuthenticated` 由后端用户信息是否已加载决定。
 * - 401 触发 refresh 拦截器（见 api/request.ts），不需要在本 store 处理。
 */
export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as UserProfile | null,
    /** 仅作为 UI 加载标志，不再作为凭证使用。 */
    initializing: true,
  }),

  getters: {
    isAuthenticated: (state): boolean => !!state.user,
    avatar: (state): string | null => state.user?.avatar || null,
    username: (state): string | undefined => state.user?.username,
  },

  actions: {
    /** 启动时尝试用 cookie 恢复用户态。失败则视为未登录。 */
    async bootstrap() {
      this.initializing = true;
      try {
        const profile = await getUserProfileApi();
        this.user = profile;
      } catch {
        this.user = null;
      } finally {
        this.initializing = false;
      }
    },

    async _loadProfileAndGoHome() {
      try {
        const profile = await getUserProfileApi();
        this.user = profile;
        await router.push('/dashboard');
      } catch (e) {
        console.error('登录成功但获取用户信息失败', e);
        this.clearAuth();
        throw e;
      }
    },

    async loginWithCredentials(data: LoginData) {
      // 后端在响应体里仍返回 access/refresh（便于调试），但 cookie 已写入。
      await loginApi(data);
      await this._loadProfileAndGoHome();
    },

    async loginWithGitHub(data: GitHubLoginData) {
      await githubLoginApi(data);
      await this._loadProfileAndGoHome();
    },

    clearAuth() {
      this.user = null;
      // 防御性清理旧版本残留的 localStorage token
      try { localStorage.removeItem('token'); } catch { /* ignore */ }
    },

    async logout() {
      try {
        // 通知后端清 cookie
        await fetch('/api/v1/auth/logout/', {
          method: 'POST',
          credentials: 'include',
        });
      } catch {
        // 忽略网络错误，本地清状态即可
      }
      this.clearAuth();
      router.push('/login');
    },
  },
});
