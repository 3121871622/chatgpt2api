<template>
  <div class="channel-page">
    <PagePanel class="space-y-5">
      <PanelHeader title="渠道管理" align="start">
        <template #copy>
          <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
            管理绘画、视频与文本模型的上游渠道：配置渠道协议、基础地址、API Key、模型绑定、优先级、权重、并发和超时。支持同一模型绑定多个渠道，按优先级优先、同优先级按权重调度。
          </p>
          <p class="mt-1 text-[11px] text-muted-foreground">渠道记录的 API Key 加密保存且列表只显示预览；模型是否可调用及用户端展示由「模型价格」中的上架状态和定价控制。</p>
        </template>
        <template #actions>
          <Button size="sm" variant="outline" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</Button>
          <Button size="sm" variant="primary" @click="openCreate">添加渠道</Button>
        </template>
      </PanelHeader>

      <div class="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div class="rounded-xl border border-border bg-card px-4 py-3">
          <p class="text-[11px] text-muted-foreground">全部渠道</p>
          <p class="mt-1 font-mono text-xl font-semibold text-foreground">{{ channels.length }}</p>
        </div>
        <div class="rounded-xl border border-border bg-card px-4 py-3">
          <p class="text-[11px] text-muted-foreground">已启用</p>
          <p class="mt-1 font-mono text-xl font-semibold text-emerald-600">{{ enabledCount }}</p>
        </div>
        <div class="rounded-xl border border-border bg-card px-4 py-3">
          <p class="text-[11px] text-muted-foreground">绑定模型</p>
          <p class="mt-1 font-mono text-xl font-semibold text-foreground">{{ modelCount }}</p>
        </div>
        <div class="rounded-xl border border-border bg-card px-4 py-3">
          <p class="text-[11px] text-muted-foreground">文本 / 绘画 / 视频</p>
          <p class="mt-1 font-mono text-sm font-semibold text-foreground">{{ capabilityCounts.text }} / {{ capabilityCounts.image }} / {{ capabilityCounts.video }}</p>
        </div>
      </div>

      <CalloutBox v-if="error" tone="error" size="sm">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="break-words">{{ error }}</span>
          <Button size="xs" variant="outline" @click="load">重试</Button>
        </div>
      </CalloutBox>

      <div class="flex flex-wrap items-center gap-2">
        <Input v-model="query" block root-class="min-w-[15rem] max-w-sm flex-1" placeholder="搜索渠道名、协议、模型或地址" aria-label="搜索渠道" />
        <select v-model="statusFilter" class="h-10 rounded-lg border border-border bg-card px-3 text-sm text-foreground outline-none focus:border-primary" aria-label="渠道状态筛选">
          <option value="all">全部状态</option>
          <option value="enabled">已启用</option>
          <option value="disabled">已停用</option>
        </select>
        <span class="text-xs text-muted-foreground">显示 {{ visibleChannels.length }} / {{ channels.length }} 个渠道</span>
      </div>

      <TableShell
        unframed
        hover-rows
        sticky-header
        scroll-mode="page"
        :loading="loading && channels.length === 0"
        loading-title="正在加载渠道"
        loading-description="读取渠道协议、模型绑定与调度配置。"
        :show-empty="!loading && visibleChannels.length === 0"
        :empty-colspan="7"
        :empty-title="error ? '渠道加载失败' : (channels.length ? '没有匹配的渠道' : '还没有渠道')"
        :empty-description="error || (channels.length ? '调整搜索关键词或状态筛选后再试。' : '点击右上角「添加渠道」创建第一个上游渠道。')"
        table-class="w-full min-w-[1060px] text-left text-sm"
        head-class="normal-case tracking-normal"
      >
        <template #head>
          <tr>
            <th class="py-3 pl-4 pr-4">渠道</th>
            <th class="py-3 pr-4">上游地址</th>
            <th class="py-3 pr-4">模型绑定</th>
            <th class="py-3 pr-4">调度</th>
            <th class="py-3 pr-4">认证</th>
            <th class="py-3 pr-4">状态</th>
            <th class="py-3 pl-4 pr-4 text-right">操作</th>
          </tr>
        </template>
        <tr v-for="channel in visibleChannels" :key="channel.id" class="border-t border-border">
          <td class="py-3 pl-4 pr-4 align-top">
            <p class="break-words font-medium text-foreground">{{ channel.name }}</p>
            <p class="mt-1 text-[11px] text-muted-foreground">{{ channel.protocol_label || channel.protocol }} · ID {{ channel.id }}</p>
            <div class="mt-1 flex flex-wrap gap-1">
              <StateBadge v-for="cap in channel.capabilities" :key="cap" tone="info" size="xs" shape="rounded">
                {{ cap === 'text' ? '文本' : cap === 'image' ? '绘画' : '视频' }}
              </StateBadge>
            </div>
            <p v-if="(channel.groups || []).length" class="mt-1 text-[11px] text-muted-foreground">分组：{{ (channel.groups || []).join('、') }}</p>
          </td>
          <td class="max-w-[18rem] py-3 pr-4 align-top"><p class="break-all font-mono text-[11px] text-muted-foreground">{{ channel.base_url || '未填写' }}</p></td>
          <td class="max-w-[18rem] py-3 pr-4 align-top">
            <div class="flex flex-wrap gap-1">
              <StateBadge v-for="model in channel.models.slice(0, 4)" :key="model" tone="muted" size="xs" shape="rounded">{{ model }}</StateBadge>
              <span v-if="channel.models.length > 4" class="text-[11px] text-muted-foreground">+{{ channel.models.length - 4 }}</span>
              <span v-if="!channel.models.length" class="text-xs text-muted-foreground">未绑定模型</span>
            </div>
          </td>
          <td class="py-3 pr-4 align-top text-xs leading-5">
            <span>优先级 <b class="font-mono">{{ channel.priority }}</b></span><br />
            <span>权重 <b class="font-mono">{{ channel.weight }}</b> · 并发 {{ channel.concurrency_limit || '不限' }}</span><br />
            <span>超时 {{ channel.timeout_seconds }}s</span>
          </td>
          <td class="py-3 pr-4 align-top text-xs">
            <span v-if="channel.api_key_configured" class="text-emerald-600">已配置</span>
            <span v-else class="text-muted-foreground">未配置</span>
            <p v-if="channel.api_key_preview" class="mt-1 font-mono text-[11px] text-muted-foreground">{{ channel.api_key_preview }}</p>
          </td>
          <td class="py-3 pr-4 align-top">
            <StateBadge :tone="channel.enabled ? 'success' : 'muted'" size="xs" shape="rounded">{{ channel.enabled ? '已启用' : '已停用' }}</StateBadge>
          </td>
          <td class="py-3 pl-4 pr-4 align-top">
            <div class="flex flex-wrap justify-end gap-1.5">
              <Button size="xs" variant="outline" @click="openEdit(channel)">编辑</Button>
              <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="deletingId === channel.id" @click="remove(channel)">{{ deletingId === channel.id ? '删除中…' : '删除' }}</Button>
            </div>
          </td>
        </tr>
      </TableShell>
    </PagePanel>

    <ChannelEditorModal :open="editorOpen" :channel="editingChannel" @close="editorOpen = false" @saved="onSaved" />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox, Input, TableShell } from 'nanocat-ui'
import type { AdminModelChannel } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PagePanel from '@/components/ai/PagePanel.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import ChannelEditorModal from '@/views/channels/ChannelEditorModal.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'

const toast = useToast()
const confirmDialog = useConfirmDialog()
const loading = ref(false)
const error = ref('')
const channels = ref<AdminModelChannel[]>([])
const query = ref('')
const statusFilter = ref('all')
const deletingId = ref<number | null>(null)
const editorOpen = ref(false)
const editingChannel = ref<AdminModelChannel | null>(null)

const enabledCount = computed(() => channels.value.filter((row) => row.enabled).length)
const modelCount = computed(() => new Set(channels.value.flatMap((row) => row.models)).size)
const capabilityCounts = computed(() => ({
  text: channels.value.filter((row) => row.capabilities.includes('text')).length,
  image: channels.value.filter((row) => row.capabilities.includes('image')).length,
  video: channels.value.filter((row) => row.capabilities.includes('video')).length,
}))
const visibleChannels = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  return channels.value.filter((row) => {
    if (statusFilter.value === 'enabled' && !row.enabled) return false
    if (statusFilter.value === 'disabled' && row.enabled) return false
    if (!keyword) return true
    return [row.name, row.protocol, row.protocol_label, row.base_url, ...row.models].some(
      (value) => String(value || '').toLowerCase().includes(keyword),
    )
  })
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    channels.value = await userCenterAdminApi.listModelChannels()
  } catch (err) {
    error.value = errorMessage(err, '渠道加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate(): void {
  editingChannel.value = null
  editorOpen.value = true
}
function openEdit(channel: AdminModelChannel): void {
  editingChannel.value = channel
  editorOpen.value = true
}
async function onSaved(): Promise<void> {
  editorOpen.value = false
  await load()
}
async function remove(channel: AdminModelChannel): Promise<void> {
  const confirmed = await confirmDialog.ask({
    title: '删除渠道',
    message: `确定删除渠道「${channel.name}」吗？删除后该渠道的模型绑定与密钥配置将不可恢复。`,
    confirmText: '删除', cancelText: '取消',
  })
  if (!confirmed) return
  deletingId.value = channel.id
  try {
    await userCenterAdminApi.deleteModelChannel(channel.id)
    toast.success('渠道已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除渠道失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => { void load() })
</script>
