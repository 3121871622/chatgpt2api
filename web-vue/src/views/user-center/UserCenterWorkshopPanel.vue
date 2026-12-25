<template>
  <div class="space-y-4">
    <PanelHeader title="创意工坊" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          管理用户端「创意工坊」作品：提示词、样图、推荐模型与上下架。可从现有提示词库导入带预览图的条目，再人工调整。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="importing" @click="importPrompts">
          {{ importing ? '导入中...' : '从提示词库导入' }}
        </Button>
        <Button size="sm" variant="primary" @click="openCreate">新增作品</Button>
        <Button size="sm" variant="outline" :disabled="loading" @click="load">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="grid gap-3 sm:grid-cols-4">
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">作品总数</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ items.length }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">已发布（用户可见）</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ publishedCount }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">草稿 / 已下架</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ items.length - publishedCount }}</p>
      </div>
      <div class="rounded-xl border border-border bg-card p-4">
        <p class="text-[11px] text-muted-foreground">视频作品</p>
        <p class="mt-1 font-mono text-lg font-semibold text-foreground">{{ videoCount }}</p>
      </div>
    </div>

    <div class="overflow-x-auto rounded-xl border border-border">
      <table class="w-full min-w-[960px] text-left text-sm">
        <thead class="border-b border-border bg-muted/30 text-xs text-muted-foreground">
          <tr>
            <th class="px-4 py-3 font-medium">样图</th>
            <th class="px-4 py-3 font-medium">作品信息</th>
            <th class="px-4 py-3 font-medium">类型 / 模型</th>
            <th class="px-4 py-3 font-medium">标签</th>
            <th class="px-4 py-3 font-medium">状态</th>
            <th class="px-4 py-3 font-medium">排序</th>
            <th class="px-4 py-3 text-right font-medium">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!loading && items.length === 0">
            <td colspan="7" class="px-4 py-10 text-center text-xs text-muted-foreground">
              暂无创意工坊作品，点击「从提示词库导入」或「新增作品」开始。
            </td>
          </tr>
          <tr v-for="item in items" :key="item.id" class="border-t border-border align-top">
            <td class="px-4 py-3">
              <div class="h-16 w-20 overflow-hidden rounded-lg border border-border bg-muted">
                <img v-if="item.cover_url" :src="item.cover_url" :alt="item.title" class="h-full w-full object-cover" loading="lazy" />
                <span v-else class="flex h-full w-full items-center justify-center text-[11px] text-muted-foreground">无样图</span>
              </div>
            </td>
            <td class="px-4 py-3">
              <p class="text-sm font-medium text-foreground">{{ item.title }}</p>
              <p v-if="item.description" class="mt-1 line-clamp-2 max-w-sm text-xs leading-5 text-muted-foreground">{{ item.description }}</p>
              <p v-if="item.source_name" class="mt-1 text-[11px] text-muted-foreground">来源：{{ item.source_name }}</p>
            </td>
            <td class="px-4 py-3">
              <StateBadge :tone="item.type === 'video' ? 'warning' : item.image_mode === 'edit' ? 'warning' : 'info'" size="xs" shape="rounded">{{ modeLabel(item) }}</StateBadge>
              <p class="mt-1.5 font-mono text-[11px] text-muted-foreground">{{ item.model || '—' }}</p>
            </td>
            <td class="px-4 py-3">
              <div v-if="item.tags?.length" class="flex max-w-[200px] flex-wrap gap-1">
                <span v-for="tag in item.tags.slice(0, 4)" :key="tag" class="rounded-md bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">{{ tag }}</span>
              </div>
              <span v-else class="text-[11px] text-muted-foreground">—</span>
            </td>
            <td class="px-4 py-3">
              <StateBadge :tone="statusTone(item.status)" size="xs" shape="rounded">{{ statusLabel(item.status) }}</StateBadge>
            </td>
            <td class="px-4 py-3 font-mono text-xs text-muted-foreground">{{ item.sort_weight ?? 0 }}</td>
            <td class="px-4 py-3 text-right">
              <div class="flex justify-end gap-1">
                <Button size="xs" variant="outline" @click="openEdit(item)">编辑</Button>
                <Button size="xs" variant="ghost" root-class="text-rose-600" @click="removeItem(item)">删除</Button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UserCenterFormModal
      :open="dialogOpen"
      :title="editingId ? `编辑作品 · ${form.title || ''}` : '新增创意工坊作品'"
      subtitle="提示词会作为作品快照保存；已有 Prompt Library 条目的引用与来源会自动保留。"
      :busy="saving"
      busy-text="保存中..."
      confirm-text="保存作品"
      @close="closeDialog"
      @save="saveItem"
    >
      <CalloutBox v-if="formError" tone="error" size="sm">{{ formError }}</CalloutBox>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="作品标题" required>
          <Input v-model="form.title" block placeholder="例如：清晨海边玻璃小屋" />
        </FormField>
        <FormField label="类型">
          <select v-model="form.type" class="h-10 w-full rounded-lg border border-border bg-card px-2 text-sm text-foreground">
            <option value="image">图片</option>
            <option value="video">视频（暂展示，不开启创作）</option>
          </select>
        </FormField>
      </div>
      <FormField label="创作模式" hint="图片编辑会要求用户在上传区提供参考图；图片生成不需要上传。视频暂只展示。">
        <select v-model="form.image_mode" class="h-10 w-full rounded-lg border border-border bg-card px-2 text-sm text-foreground">
          <option value="generate">图片生成</option>
          <option value="edit">图片编辑（需上传参考图）</option>
        </select>
      </FormField>
      <FormField label="完整提示词" required>
        <textarea v-model="form.prompt" rows="7" maxlength="50000" class="ui-textarea-sm w-full" placeholder="粘贴完整提示词；详情页和开始创作都会使用这段文本。"></textarea>
      </FormField>
      <FormField label="作品说明">
        <textarea v-model="form.description" rows="2" maxlength="5000" class="ui-textarea-sm w-full" placeholder="给用户的简短说明（可选）"></textarea>
      </FormField>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="样图 URL" hint="用于卡片和详情展示；建议填写可访问的图片地址。">
          <Input v-model="form.cover_url" block placeholder="https://.../cover.jpg" />
        </FormField>
        <FormField label="来源链接" hint="原文或作者链接（可选）。">
          <Input v-model="form.credit_url" block placeholder="https://..." />
        </FormField>
      </div>
      <div class="grid gap-3 sm:grid-cols-3">
        <FormField label="推荐模型">
          <Input v-model="form.model" block placeholder="gpt-image-2" />
        </FormField>
        <FormField label="作者">
          <Input v-model="form.author" block placeholder="可选" />
        </FormField>
        <FormField label="分类">
          <Input v-model="form.category" block placeholder="可选" />
        </FormField>
      </div>
      <div class="grid gap-3 sm:grid-cols-3">
        <FormField label="标签" hint="用逗号分隔。">
          <Input v-model="form.tags" block placeholder="人像, 胶片" />
        </FormField>
        <FormField label="排序" hint="数值越小越靠前。">
          <Input v-model="form.sort_weight" type="number" block root-class="font-mono" />
        </FormField>
        <FormField label="状态">
          <select v-model="form.status" class="h-10 w-full rounded-lg border border-border bg-card px-2 text-sm text-foreground">
            <option value="draft">草稿</option>
            <option value="published">已发布</option>
            <option value="hidden">已下架</option>
          </select>
        </FormField>
      </div>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, FormField, Input } from 'nanocat-ui'
import type { AdminWorkshopItem, AdminWorkshopItemPayload } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const items = ref<AdminWorkshopItem[]>([])
const loading = ref(false)
const importing = ref(false)
const error = ref('')
const dialogOpen = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const formError = ref('')
const form = reactive({
  title: '', type: 'image', image_mode: 'generate', prompt: '', description: '', cover_url: '', credit_url: '',
  model: 'gpt-image-2', author: '', category: '', tags: '', sort_weight: '0', status: 'draft',
})

const publishedCount = computed(() => items.value.filter((item) => item.status === 'published').length)
const videoCount = computed(() => items.value.filter((item) => item.type === 'video').length)

function statusLabel(status: string | undefined): string {
  if (status === 'published') return '已发布'
  if (status === 'hidden') return '已下架'
  return '草稿'
}
function modeLabel(item: AdminWorkshopItem): string {
  if (item.type === 'video') return '视频'
  return item.image_mode === 'edit' ? '图片编辑' : '图片生成'
}
function statusTone(status: string | undefined): 'success' | 'warning' | 'muted' {
  if (status === 'published') return 'success'
  if (status === 'hidden') return 'warning'
  return 'muted'
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await userCenterAdminApi.listWorkshopItems()
  } catch (err) {
    error.value = errorMessage(err, '创意工坊作品加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

async function importPrompts() {
  if (importing.value) return
  importing.value = true
  try {
    const result = await userCenterAdminApi.importWorkshopPrompts(12)
    toast.success(`已从提示词库导入 ${result.imported} 件作品`)
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '导入提示词库失败'))
  } finally {
    importing.value = false
  }
}

function resetForm() {
  Object.assign(form, {
    title: '', type: 'image', image_mode: 'generate', prompt: '', description: '', cover_url: '', credit_url: '',
    model: 'gpt-image-2', author: '', category: '', tags: '', sort_weight: '0', status: 'draft',
  })
  formError.value = ''
}

function openCreate() {
  editingId.value = null
  resetForm()
  dialogOpen.value = true
}

function openEdit(item: AdminWorkshopItem) {
  editingId.value = item.id
  Object.assign(form, {
    title: item.title || '', type: item.type || 'image', image_mode: item.image_mode || 'generate', prompt: item.prompt || '',
    description: item.description || '', cover_url: item.cover_url || '', credit_url: item.credit_url || '',
    model: item.model || '', author: item.author || '', category: item.category || '',
    tags: (item.tags || []).join(', '), sort_weight: String(item.sort_weight ?? 0), status: item.status || 'draft',
  })
  formError.value = ''
  dialogOpen.value = true
}

function closeDialog() { if (!saving.value) dialogOpen.value = false }

async function saveItem() {
  if (saving.value) return
  formError.value = ''
  const title = form.title.trim()
  const prompt = form.prompt.trim()
  if (!title || !prompt) { formError.value = '请填写作品标题和完整提示词'; return }
  const sortWeight = Number(form.sort_weight)
  if (!Number.isInteger(sortWeight)) { formError.value = '排序必须是整数'; return }
  saving.value = true
  try {
    const payload: AdminWorkshopItemPayload = {
      title, type: form.type, image_mode: form.image_mode, prompt, description: form.description.trim(),
      cover_url: form.cover_url.trim(), credit_url: form.credit_url.trim(), model: form.model.trim(),
      author: form.author.trim(), category: form.category.trim(),
      tags: form.tags.split(',').map((tag) => tag.trim()).filter(Boolean),
      sort_weight: sortWeight, status: form.status,
    }
    if (editingId.value) await userCenterAdminApi.updateWorkshopItem(editingId.value, payload)
    else await userCenterAdminApi.createWorkshopItem(payload)
    toast.success('创意工坊作品已保存')
    dialogOpen.value = false
    await load()
  } catch (err) {
    formError.value = errorMessage(err, '创意工坊作品保存失败')
  } finally {
    saving.value = false
  }
}

async function removeItem(item: AdminWorkshopItem) {
  const confirmed = await confirmDialog.ask({
    title: '删除创意工坊作品',
    message: `确认删除「${item.title}」吗？删除后无法恢复。`,
    confirmText: '删除', cancelText: '取消',
  })
  if (!confirmed) return
  try {
    await userCenterAdminApi.deleteWorkshopItem(item.id)
    toast.success('作品已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '作品删除失败'))
  }
}

onMounted(() => { void load() })
</script>
