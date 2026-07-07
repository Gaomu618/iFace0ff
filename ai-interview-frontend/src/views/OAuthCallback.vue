<template>
  <div class="callback-container">
    <el-icon class="is-loading" :size="50"><Loading /></el-icon>
    <p>正在通过第三方平台授权，请稍候...</p>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import { useAuthStore } from '@/store/modules/auth';
import { connectGitHubApi } from '@/api/modules/user';
import { confirmGitHubLinkApi, getOAuthStateApi } from '@/api/modules/auth';
import { Loading } from '@element-plus/icons-vue';

const route = useRoute();
const router = useRouter();
const authStore = useAuthStore();

/**
 * Sprint 5: 当后端返回 409 + code=oauth_link_required 时，
 * 弹出二次确认弹窗。用户确认后调用 confirmGitHubLinkApi 给后端 session 打标，
 * 接着重新拿 state 并跳转 GitHub，让后端允许接管。
 */
async function handleOAuthLinkRequired(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '您的 GitHub 邮箱已在本站注册。继续将把 GitHub 身份绑定到现有账号。',
      '账号关联确认',
      {
        confirmButtonText: '确认关联',
        cancelButtonText: '取消',
        type: 'warning',
      },
    );
  } catch {
    // 用户取消
    ElMessage.info('已取消关联，您可以登录已有账号后再到"账号绑定"页面手动操作。');
    await router.push('/login');
    return;
  }

  try {
    await confirmGitHubLinkApi();
    // 重新拿 state 并跳 GitHub；code 已经在 URL 里，复用即可
    const { state } = await getOAuthStateApi();
    sessionStorage.setItem('oauth_state', state);
    const redirectUri = window.location.origin + '/oauth/callback';
    const clientID = import.meta.env.VITE_GITHUB_CLIENT_ID;
    const githubAuthUrl =
      `https://github.com/login/oauth/authorize?client_id=${clientID}` +
      `&redirect_uri=${encodeURIComponent(redirectUri)}` +
      `&scope=user:email&state=${encodeURIComponent(state)}`;
    window.location.href = githubAuthUrl;
  } catch (e) {
    ElMessage.error('授权失败，请稍后再试。');
    await router.push('/login');
  }
}

onMounted(async () => {
  const code = route.query.code as string;
  const stateFromUrl = (route.query.state as string) || sessionStorage.getItem('oauth_state') || '';
  const flow = localStorage.getItem('oauth_flow');

  if (code) {
    localStorage.removeItem('oauth_flow');
    sessionStorage.removeItem('oauth_state');

    if (flow === 'login') {
      try {
        await authStore.loginWithGitHub({ code, state: stateFromUrl });
        ElMessage.success('GitHub 授权登录成功！');
      } catch (error: any) {
        // Sprint 5: 邮箱冲突时引导用户走二次确认流程
        if (error?.response?.data?.code === 'oauth_link_required') {
          await handleOAuthLinkRequired();
          return;
        }
        ElMessage.error(error?.response?.data?.error || 'GitHub 登录流程失败，请重试。');
        await router.push('/login');
      }
    } else if (flow === 'connect') {
      try {
        await connectGitHubApi(code);
        ElMessage.success('GitHub 账户绑定成功！');
      } catch (error) {
        ElMessage.error("绑定失败，该 GitHub 账户可能已被其他用户使用。");
      } finally {
        await router.push('/dashboard/profile');
      }
    } else {
      ElMessage.error('未知的授权流程。');
      await router.push('/login');
    }
  } else {
    const error = route.query.error_description as string;
    ElMessage.warning(error || '您取消了授权。');
    await router.push('/login');
  }
});
</script>

<style scoped>
.callback-container { display: flex; flex-direction: column; justify-content: center; align-items: center; height: 100vh; gap: 20px; color: #606266; }
</style>