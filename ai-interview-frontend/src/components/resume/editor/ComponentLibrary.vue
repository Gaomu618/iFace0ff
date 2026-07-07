<!-- src/components/resume/editor/ComponentLibrary.vue -->
<template>
  <div class="component-library">
    <h3 class="panel-title">我的简历模块</h3>
    <p class="panel-desc">点击下方模块进行编辑，或拖拽调整顺序</p>
    
    <draggable
      v-model="allModules"
      item-key="id"
      handle=".drag-indicator"
      class="added-modules-list"
    >
      <template #item="{ element }">
        <div
          class="added-module-item"
          :class="{ 'is-active': element.id === editorStore.selectedComponentId }"
          @click="scrollToModule(element.id)"
        >
          <el-icon class="drag-indicator"><Rank /></el-icon>
          <span>{{ element.title }}</span>
          <el-icon class="delete-icon" @click.stop="editorStore.deleteComponent(element.id)"><Close /></el-icon>
        </div>
      </template>
    </draggable>

    <div class="add-module-btn" @click="dialogVisible = true">
      <el-icon><Plus /></el-icon>
      <span>添加模块</span>
    </div>

    <el-dialog v-model="dialogVisible" title="添加新模块" width="60%">
      <div class="module-pool">
        <div 
          v-for="template in availableTemplates" 
          :key="template.componentName"
          class="module-pool-item"
          @click="addModule(template)"
        >
          <el-icon><component :is="template.icon" /></el-icon>
          <span>{{ template.title }}</span>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick } from 'vue';
import draggable from 'vuedraggable';
import { ElMessage } from 'element-plus';
import { useResumeEditorStore, type ResumeComponent } from '@/store/modules/resumeEditor';
import { allTemplates, type ModuleTemplate } from '@/resume-templates/template-definitions';
import { Rank, Close, Plus } from '@element-plus/icons-vue';

const editorStore = useResumeEditorStore();
const dialogVisible = ref(false);

const allModules = computed<ResumeComponent[]>({
  get: () => [...editorStore.resumeJson.sidebar, ...editorStore.resumeJson.main],
  set: (value) => {
    const sidebarTypes = ['BaseInfo', 'Skills'];
    const sidebar: ResumeComponent[] = [];
    const main: ResumeComponent[] = [];
    value.forEach(comp => {
      if (sidebarTypes.includes(comp.moduleType)) {
        sidebar.push(comp);
      } else {
        main.push(comp);
      }
    });
    editorStore.updateResumeJson({ sidebar, main });
  }
});

const availableTemplates = computed(() => {
  const addedComponentNames = new Set(allModules.value.map(c => c.componentName));
  return allTemplates.filter(t => !addedComponentNames.has(t.componentName));
});

const addModule = (template: ModuleTemplate) => {
  editorStore.addComponent(template.componentName);
  dialogVisible.value = false;
};

const scrollToModule = (moduleId: string) => {
  // 1. 选中该模块（画布上对应元素会加上 .is-selected 高亮）
  editorStore.selectComponent(moduleId);

  // 2. 等待 DOM 更新（class 变化 nextTick）后滚动到对应画布模块
  void nextTick(() => {
    // 画布容器可滚动；这里查找任意一个匹配的画布节点
    const target = document.querySelector<HTMLElement>(
      `.canvas-component-item.is-selected, [data-component-id="${moduleId}"]`,
    );
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    } else {
      // 画布可能尚未渲染该模块，提示一下
      ElMessage.warning('画布上找不到该模块，请确认已添加到简历');
    }
  });
};
</script>

<style scoped>
/* 样式保持不变 */
.panel-title { font-size: 16px; font-weight: 600; margin-bottom: 8px; }
.panel-desc { font-size: 12px; color: #999; margin-bottom: 16px; }
.added-modules-list { display: flex; flex-direction: column; gap: 8px; margin-bottom: 16px; }
.added-module-item { display: flex; align-items: center; padding: 8px 12px; border: 1px solid #e8e8e8; border-radius: 4px; cursor: pointer; background-color: #fff; }
.added-module-item.is-active { border-color: #409eff; background-color: #ecf5ff; }
.drag-indicator { cursor: grab; color: #999; margin-right: 8px; }
.delete-icon { margin-left: auto; color: #999; cursor: pointer; }
.delete-icon:hover { color: #f56c6c; }
.add-module-btn { display: flex; align-items: center; justify-content: center; width: 100%; padding: 10px; border: 1px dashed #dcdfe6; border-radius: 4px; color: #409eff; cursor: pointer; background-color: #f9f9f9; }
.add-module-btn:hover { border-color: #409eff; background-color: #ecf5ff; }
.module-pool { display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: 16px; }
.module-pool-item { display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 16px 8px; border: 1px solid #e8e8e8; border-radius: 4px; cursor: pointer; }
.module-pool-item:hover { border-color: #409eff; color: #409eff; }
.module-pool-item .el-icon { font-size: 24px; margin-bottom: 8px; }
</style>