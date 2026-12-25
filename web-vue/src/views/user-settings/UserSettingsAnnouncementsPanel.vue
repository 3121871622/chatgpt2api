<template>
  <div class="space-y-4">
    <PanelHeader title="公告管理" align="start">
      <template #copy>
        <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
          发布在用户端概览页展示的站点公告。支持置顶、启用/停用和三种提示样式；关闭或删除后用户端立即不再展示。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
        <Button size="sm" variant="primary" @click="openCreate">新建公告</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="break-words">{{ error }}</span>
        <Button size="xs" variant="outline" @click="load">重试</Button>
      </div>
    </CalloutBox>

    <div class="overflow-hidden rounded-2xl border border-border bg-card">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p class="text-sm font-medium text-foreground">全部公告</p>
        <p class="text-xs text-muted-foreground">共 {{ items.length }} 条</p>
      </div>
      <div v-if="loading && !items.length" class="px-4 py-8 text-center text-xs text-muted-foreground">正在加载公告…</div>
      <div v-else-if="!items.length" class="px-4 py-8 text-center text-xs text-muted-foreground">还没有公告，点击右上角新建。</div>
      <div v-else class="divide-y divide-border">
        <div v-for="item in items" :key="item.id" class="px-4 py-3">
          <div class="flex flex-wrap items-start justify-between gap-3">
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <p class="break-words text-sm font-medium text-foreground">{{ item.title }}</p>
                <StateBadge v-if="item.pinned" tone="info" size="xs" shape="rounded">置顶</StateBadge>
                <StateBadge :tone="item.enabled ? 'success' : 'muted'" size="xs" shape="rounded">{{ item.enabled ? '展示中' : '已停用' }}</StateBadge>
              </div>
              <p class="mt-2 whitespace-pre-wrap break-words text-xs leading-5 text-muted-foreground">{{ item.body }}</p>
              <p class="mt-1 text-[11px] text-muted-foreground">更新 {{ formatDateTime(item.updated_at || item.created_at) }} · 样式 {{ toneLabel(item.tone) }}</p>
            </div>
            <div class="flex flex-wrap gap-1.5">
              <Button size="xs" variant="outline" @click="openEdit(item)">编辑</Button>
              <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="deletingId === item.id" @click="remove(item)">{{ deletingId === item.id ? '删除中…' : '删除' }}</Button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <UserCenterFormModal
      :open="modalOpen"
      :title="editingId ? '编辑公告' : '新建公告'"
      subtitle="公告会显示在所有已登录用户的用户端概览页。"
      :busy="saving"
      busy-text="保存中…"
      :confirm-text="editingId ? '保存修改' : '发布公告'"
      @close="closeModal"
      @save="save"
    >
      <div class="up-fieldspace">
        <label class="text-xs font-medium text-muted-foreground">
          标题
          <Input v-model="form.title" block root-class="mt-2" placeholder="例如：系统维护通知" maxlength="200" />
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          正文
          <textarea
            v-model="form.body"
            rows="5"
            class="mt-2 w-full rounded-lg border border-border bg-card px-3 py-2 text-sm text-foreground outline-none focus:border-primary"
            maxlength="10000"
            placeholder="请输入公告内容"
          ></textarea>
        </label>
        <label class="text-xs font-medium text-muted-foreground">
          提示样式
          <select v-model="form.tone" class="mt-2 h-10 w-full rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary">
            <option value="info">信息（蓝）</option>
            <option value="success">成功（绿）</option>
            <option value="warning">提醒（黄）</option>
          </select>
        </label>
        <div class="flex flex-wrap gap-5">
          <Checkbox v-model="form.enabled">启用并在用户端展示</Checkbox>
          <Checkbox v-model="form.pinned">置顶</Checkbox>
        </div>
      </div>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, Checkbox, Input } from 'nanocat-ui'
import type { AdminAnnouncement } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime } from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const items = ref<AdminAnnouncement[]>([])
const deletingId = ref<number | null>(null)
const modalOpen = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({ title: '', body: '', tone: 'info', enabled: true, pinned: false })

function toneLabel(tone: string): string {
  if (tone === 'success') return '成功'
  if (tone === 'warning') return '提醒'
  return '信息'
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    items.value = await userCenterAdminApi.listAnnouncements()
  } catch (err) {
    error.value = errorMessage(err, '公告加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.title = ''
  form.body = ''
  form.tone = 'info'
  form.enabled = true
  form.pinned = false
  modalOpen.value = true
}

function openEdit(item: AdminAnnouncement) {
  editingId.value = item.id
  form.title = item.title
  form.body = item.body
  form.tone = item.tone || 'info'
  form.enabled = item.enabled
  form.pinned = item.pinned
  modalOpen.value = true
}

function closeModal() {
  if (saving.value) return
  modalOpen.value = false
}

async function save() {
  if (saving.value) return
  if (!form.title.trim() || !form.body.trim()) {
    toast.error('公告标题和正文不能为空')
    return
  }
  saving.value = true
  try {
    const payload = {
      title: form.title.trim(),
      body: form.body.trim(),
      tone: form.tone,
      enabled: form.enabled,
      pinned: form.pinned,
      starts_at: '',
      expires_at: '',
    }
    if (editingId.value) await userCenterAdminApi.updateAnnouncement(editingId.value, payload)
    else await userCenterAdminApi.createAnnouncement(payload)
    toast.success(editingId.value ? '公告已更新' : '公告已发布')
    modalOpen.value = false
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '保存公告失败'))
  } finally {
    saving.value = false
  }
}

async function remove(item: AdminAnnouncement) {
  const confirmed = await confirmDialog.ask({
    title: '删除公告',
    message: `确定删除公告「${item.title}」吗？删除后不可恢复。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  deletingId.value = item.id
  try {
    await userCenterAdminApi.deleteAnnouncement(item.id)
    toast.success('公告已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除公告失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => { void load() })
</script>

<style scoped>
.up-fieldspace {
  display: flex;
  flex-direction: column;
  gap: 14px;
}
</style>
