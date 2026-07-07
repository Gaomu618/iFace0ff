<template>
  <div class="template-market-container p-8">
    <h1 class="text-3xl font-bold mb-6">简历模板市场</h1>
    <div v-if="templateStore.isLoading" v-loading="true" style="height: 300px;"></div>
    <el-row :gutter="20" v-else>
      <el-col
        v-for="template in templateStore.templates"
        :key="template.id"
        :xs="24" :sm="12" :md="8" :lg="6"
        class="mb-5"
      >
        <el-card shadow="hover" :body-style="{ padding: '0px' }">
          <img :src="template.preview_image" class="w-full h-auto object-cover" style="aspect-ratio: 3/4;" />
          <div class="p-4">
            <h3 class="font-semibold">{{ template.name }}</h3>
            <p class="text-sm text-gray-500 mt-1 h-10 overflow-hidden">{{ template.description }}</p>
            <div class="mt-4 flex justify-end">
              <el-button type="primary" @click="useThisTemplate(template)">使用此模板</el-button>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue';
import { useTemplateStore } from '@/store/modules/template';
import type { ResumeTemplateItem } from '@/api/modules/template';
import { ElRow, ElCol, ElCard, ElButton, ElMessage } from 'element-plus';
import { useRouter } from 'vue-router';
import { useResumeEditorStore } from '@/store/modules/resumeEditor';

const templateStore = useTemplateStore();
const router = useRouter();
const editorStore = useResumeEditorStore();

onMounted(() => {
  templateStore.fetchTemplates();
});

const useThisTemplate = async (template: ResumeTemplateItem) => {
  // 1. 先把模板结构应用到 store（UI 立即可见）
  editorStore.applyTemplateStructure(template.structure_json);

  const resumeId = editorStore.resumeMeta?.id;
  if (resumeId) {
    // 2. 持久化到后端（异步），失败给出提示但仍允许跳转到编辑器
    try {
      await editorStore.saveResume();
      ElMessage.success(`已应用模板：${template.name}`);
    } catch (e) {
      console.error('保存模板失败:', e);
      ElMessage.warning('模板已加载到编辑器，但保存到服务器失败');
    }
    router.push({ name: 'ResumeEditor', params: { id: resumeId } });
  } else {
    // 没有当前简历，跳到简历管理页让用户新建后再应用
    ElMessage.info('请先选择一份简历，再应用模板');
    router.push({ name: 'ResumeManagement' });
  }
};
</script>