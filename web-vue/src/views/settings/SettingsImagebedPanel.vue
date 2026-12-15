<template>
  <div class="settings-imagebed-section">
    <div class="flex flex-wrap items-start justify-between gap-2">
      <div class="min-w-0">
        <p class="text-sm font-medium">自建 PHP 图床</p>
        <p class="mt-1 text-xs text-muted-foreground">
          出图将上传到自建 PHP 图床并返回图床 URL。图床连接参数在这里单独保存；填好域名与令牌后，再到页面顶部点「保存设置」切换存储模式。
        </p>
      </div>
      <div class="flex shrink-0 flex-wrap gap-1">
        <span class="settings-imagebed-badge" :class="imagebedDirty ? 'is-warn' : 'is-ok'">
          {{ imagebedDirty ? '参数未保存' : '参数已保存' }}
        </span>
        <span class="settings-imagebed-badge">{{ imagebedHasToken ? '令牌已配置' : '令牌未配置' }}</span>
        <span class="settings-imagebed-badge" :class="imagebedForm.enabled ? 'is-ok' : ''">
          {{ imagebedForm.enabled ? '图床已启用' : '图床未启用' }}
        </span>
      </div>
    </div>

    <div v-if="imagebedLoading && !imagebedLoaded" class="settings-imagebed-state">
      正在加载自建图床配置...
    </div>
    <div v-else-if="imagebedLoadError" class="settings-imagebed-state settings-imagebed-state--error">
      <span class="min-w-0 break-all">{{ imagebedLoadError }}</span>
      <Button size="xs" variant="outline" :disabled="imagebedLoading" @click="$emit('load')">重试</Button>
    </div>

    <template v-else>
      <CalloutBox tone="info" size="sm">
        <p>
          出图将上传到图床，返回图床 URL（图床域名 + 接口路径，例如 https://image.example.com/GPT/api.php）。
          「公开访问域名」留空时直接使用图床域名；填写后返回的图片 URL 会走该 CDN 域名。
          首次启用时请先在本面板填好域名与 API 令牌并点「保存设置」，再点页面顶部「保存设置」切换存储模式。
          还没有图床服务？点下方「下载源码」获取 PHP 图床源码包（含部署说明、Nginx 示例与配置模板）。
        </p>
      </CalloutBox>

      <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
        <FormField label="图床域名" hint="例：https://image.example.com（不含接口路径）">
          <Input
            v-model.trim="imagebedForm.base_url"
            block
            :disabled="imagebedSaving"
            placeholder="https://image.example.com"
          />
        </FormField>

        <FormField label="接口路径" hint="例：/GPT/api.php">
          <Input
            v-model.trim="imagebedForm.api_path"
            block
            :disabled="imagebedSaving"
            placeholder="/GPT/api.php"
          />
        </FormField>
      </div>

      <FormField
        label="API 令牌"
        :hint="imagebedHasToken ? '已配置令牌，留空则不修改' : '图床 API 令牌，通过请求头 X-Api-Token 传递'"
      >
        <div class="flex items-center gap-2">
          <Input
            v-model="imagebedForm.token"
            :type="tokenVisible ? 'text' : 'password'"
            block
            :disabled="imagebedSaving"
            :placeholder="imagebedHasToken ? '已配置，留空不修改' : '请输入图床 API 令牌'"
          />
          <Button size="xs" variant="outline" :disabled="imagebedSaving" @click="tokenVisible = !tokenVisible">
            {{ tokenVisible ? '隐藏' : '显示' }}
          </Button>
        </div>
      </FormField>

      <FormField label="公开访问域名" hint="可选；留空 = 使用图床域名（用于 CDN 加速）">
        <Input
          v-model.trim="imagebedForm.public_base"
          block
          :disabled="imagebedSaving"
          placeholder="可选，例如 https://cdn.example.com"
        />
      </FormField>

      <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
        <FormField label="容量上限（MB）" hint="0 = 不限">
          <Input v-model.number="imagebedForm.max_mb" type="number" min="0" step="1" block :disabled="imagebedSaving" />
        </FormField>

        <FormField label="保留时长（小时）" hint="0 = 不清理">
          <Input v-model.number="imagebedForm.retention_hours" type="number" min="0" step="1" block :disabled="imagebedSaving" />
        </FormField>

        <FormField label="定时清理间隔（分钟）" hint="默认 60，范围 5-10080">
          <Input v-model.number="imagebedForm.cleanup_interval_minutes" type="number" min="5" max="10080" step="1" block :disabled="imagebedSaving" />
        </FormField>

        <FormField label="超时（秒）" hint="默认 60，范围 5-300">
          <Input v-model.number="imagebedForm.timeout_seconds" type="number" min="5" max="300" step="1" block :disabled="imagebedSaving" />
        </FormField>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <Button
          size="xs"
          variant="primary"
          :disabled="imagebedBusy !== '' || imagebedLoading"
          @click="$emit('save')"
        >{{ imagebedBusy === 'save' ? '保存中...' : '保存设置' }}</Button>
        <Button
          size="xs"
          variant="outline"
          :disabled="imagebedBusy !== '' || imagebedLoading"
          @click="$emit('test')"
        >{{ imagebedBusy === 'test' ? '测试中...' : '测试连接' }}</Button>
        <Button
          size="xs"
          variant="outline"
          :disabled="imagebedBusy !== '' || imagebedLoading"
          @click="$emit('usage')"
        >{{ imagebedBusy === 'usage' ? '查询中...' : '查看用量' }}</Button>
        <Button
          size="xs"
          variant="outline"
          :disabled="imagebedBusy !== '' || imagebedLoading"
          @click="$emit('downloadSource')"
        >{{ imagebedBusy === 'source' ? '下载中...' : '下载源码' }}</Button>
        <Button
          size="xs"
          variant="outline"
          root-class="text-rose-600"
          :disabled="imagebedBusy !== '' || imagebedLoading"
          @click="$emit('cleanup')"
        >{{ imagebedBusy === 'cleanup' ? '清理中...' : '立即清理' }}</Button>
      </div>

      <div
        v-if="imagebedTestResult"
        class="settings-imagebed-result"
        :class="imagebedTestResult.ok ? 'is-ok' : 'is-error'"
      >
        <p class="font-medium">
          {{ imagebedTestResult.ok ? '连接成功' : '连接失败' }}
          <span v-if="latencyText"> · {{ latencyText }}</span>
        </p>
        <p v-if="imagebedTestResult.ok" class="mt-1 break-all">
          <span>存储可写：{{ storageWritableText }}</span>
          <span v-if="imagebedTestResult.php"> · PHP 版本：{{ imagebedTestResult.php }}</span>
          <span v-if="formatList"> · 支持格式：{{ formatList }}</span>
        </p>
        <p v-if="imagebedTestResult.message" class="mt-1 break-all">{{ imagebedTestResult.message }}</p>
      </div>

      <div v-if="imagebedUsageLoaded && imagebedUsage" class="settings-imagebed-usage">
        <div class="settings-imagebed-metrics">
          <div class="settings-imagebed-metric">
            <span class="settings-imagebed-metric-label">图片数</span>
            <strong class="settings-imagebed-metric-value">{{ imagebedUsage.images }}</strong>
            <span class="settings-imagebed-metric-hint">缩略图 {{ imagebedUsage.thumbs }} · 总文件 {{ imagebedUsage.total_files }}</span>
          </div>
          <div class="settings-imagebed-metric">
            <span class="settings-imagebed-metric-label">总占用</span>
            <strong class="settings-imagebed-metric-value">{{ imagebedUsage.total_mb }} MB</strong>
            <span class="settings-imagebed-metric-hint">{{ formatBytes(imagebedUsage.total_bytes) }}</span>
          </div>
          <div class="settings-imagebed-metric">
            <span class="settings-imagebed-metric-label">最旧</span>
            <strong class="settings-imagebed-metric-value">{{ formatDateTime(imagebedUsage.oldest_at) }}</strong>
          </div>
          <div class="settings-imagebed-metric">
            <span class="settings-imagebed-metric-label">最新</span>
            <strong class="settings-imagebed-metric-value">{{ formatDateTime(imagebedUsage.newest_at) }}</strong>
          </div>
        </div>
        <p v-if="usageDaysText" class="mt-2 break-all text-xs text-muted-foreground">
          最近按天：{{ usageDaysText }}
        </p>
      </div>

      <div v-if="imagebedCleanupResult" class="settings-imagebed-result is-ok">
        <p class="font-medium">
          清理完成：删除 {{ imagebedCleanupResult.removed }} 个文件，释放 {{ imagebedCleanupResult.freed_mb }} MB
        </p>
        <p v-if="cleanupAfterText" class="mt-1 text-xs text-muted-foreground">
          {{ cleanupAfterText }}
        </p>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Button, CalloutBox, FormField, Input } from 'nanocat-ui'
import type {
  ImagebedCleanupResult,
  ImagebedTestResult,
  ImagebedUsage,
} from '@/api/settings'
import { formatBytes, formatDateTime } from '@/views/settings/settingsView'
import type { ImagebedSettingsForm } from '@/views/settings/settingsImagebedRuntime'

const props = defineProps<{
  imagebedLoaded: boolean
  imagebedLoading: boolean
  imagebedLoadError: string
  imagebedBusy: string
  imagebedForm: ImagebedSettingsForm
  imagebedHasToken: boolean
  imagebedTestResult: ImagebedTestResult | null
  imagebedUsage: ImagebedUsage | null
  imagebedUsageLoaded: boolean
  imagebedCleanupResult: ImagebedCleanupResult | null
  imagebedDirty: boolean
}>()

const emit = defineEmits<{
  load: []
  save: []
  test: []
  usage: []
  downloadSource: []
  cleanup: []
}>()

const tokenVisible = ref(false)
const imagebedSaving = computed(() => props.imagebedBusy === 'save')

const latencyText = computed(() => {
  const latency = props.imagebedTestResult?.latency_ms
  if (latency === null || latency === undefined) return ''
  const value = Number(latency)
  return Number.isFinite(value) ? `延迟 ${value} ms` : ''
})

const storageWritableText = computed(() => {
  const storage = props.imagebedTestResult?.storage
  if (storage === true) return '是'
  if (storage === false) return '否'
  return '未知'
})

const formatList = computed(() => {
  const formats = props.imagebedTestResult?.formats
  if (!Array.isArray(formats) || !formats.length) return ''
  return formats.join('、')
})

const usageDaysText = computed(() => {
  const byDay = props.imagebedUsage?.by_day
  if (!Array.isArray(byDay) || !byDay.length) return ''
  return byDay
    .slice(-7)
    .map((item) => `${item.date} ${item.count} 张`)
    .join(' · ')
})

const cleanupAfterText = computed(() => {
  const after = props.imagebedCleanupResult?.after
  if (!after) return ''
  const images = after.images ?? '-'
  const totalMb = after.total_mb ?? '-'
  return `清理后：${images} 张图片 · ${totalMb} MB`
})

onMounted(() => emit('load'))
</script>

<style scoped>
.settings-imagebed-section {
  display: grid;
  gap: 10px;
  border-top: 1px solid hsl(var(--border));
  padding-top: 14px;
}

.settings-imagebed-state {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border: 1px dashed hsl(var(--border));
  border-radius: 12px;
  padding: 12px;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
}

.settings-imagebed-state--error {
  color: hsl(var(--destructive));
}

.settings-imagebed-badge {
  border: 1px solid hsl(var(--border));
  border-radius: 999px;
  padding: 2px 7px;
  font-size: 10px;
  color: hsl(var(--muted-foreground));
  white-space: nowrap;
}

.settings-imagebed-badge.is-ok {
  border-color: hsl(142 70% 40% / 0.35);
  color: hsl(142 70% 30%);
}

.settings-imagebed-badge.is-warn {
  border-color: hsl(38 92% 50% / 0.4);
  color: hsl(28 80% 38%);
}

.settings-imagebed-result {
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--background));
  padding: 10px 12px;
  font-size: 12px;
}

.settings-imagebed-result.is-ok {
  border-color: hsl(142 70% 40% / 0.35);
}

.settings-imagebed-result.is-error {
  border-color: hsl(0 72% 50% / 0.35);
}

.settings-imagebed-usage {
  border: 1px solid hsl(var(--border));
  border-radius: 12px;
  background: hsl(var(--background));
  padding: 10px 12px;
}

.settings-imagebed-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(9.5rem, 1fr));
  gap: 8px;
}

.settings-imagebed-metric {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.settings-imagebed-metric-label {
  font-size: 10px;
  color: hsl(var(--muted-foreground));
}

.settings-imagebed-metric-value {
  font-size: 13px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.settings-imagebed-metric-hint {
  font-size: 10px;
  color: hsl(var(--muted-foreground));
}
</style>
