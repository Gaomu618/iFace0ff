// src/store/modules/system.ts
import { defineStore } from 'pinia';
import { getAISettingsApi } from '@/api/modules/system';
import type { AIModelItem } from '@/api/modules/system';
import { useAuthStore } from './auth';

export const useSystemStore = defineStore('system', {
  state: () => ({
    userDefaultModel: null as AIModelItem | null,
    isLoading: false,
  }),
  getters: {
    activeModelName: (state) => state.userDefaultModel?.name || '系统默认模型',
  },
  actions: {
    async fetchUserSettings() {
      if (this.userDefaultModel) return; // 避免重复获取
      // 【核心修复】未登录时直接跳过；GET /api/v1/settings/ai/ 需要鉴权，
      // 调它会触发全局 401 拦截器弹"Token 已过期"的误导性提示。
      const authStore = useAuthStore();
      if (!authStore.isAuthenticated) return;
      this.isLoading = true;
      try {
        const settings = await getAISettingsApi();
        this.userDefaultModel = settings.ai_model;
      } catch (error) {
        console.error("无法加载用户AI设置", error);
      } finally {
        this.isLoading = false;
      }
    },
  },
});