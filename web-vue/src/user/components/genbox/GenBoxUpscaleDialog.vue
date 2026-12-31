<template>
  <AppDialog :open="true" title="图片超分" eyebrow="GENBOX · LOCAL UPSCALE" width="500px" :closable="!busy" @close="requestClose">
    <div class="up-genboxupscale">
      <p class="up-field__hint">本地超分，不调用模型，不扣额度、不写调用/计费记录。</p>
      <div v-if="currentSource" class="up-genboxupscale__img"><img :src="currentSource" alt="超分来源图" /></div>
      <fieldset class="up-genboxupscale__field">
        <legend class="up-label">放大倍数</legend>
        <label><input v-model.number="factor" type="radio" :value="2" :disabled="busy" /> 2×（长边 ×2）</label>
        <label><input v-model.number="factor" type="radio" :value="4" :disabled="busy" /> 4×（长边 ×4，长边上限 8192px）</label>
      </fieldset>
      <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      <div v-if="result" class="up-genboxupscale__result">
        <img :src="result.url" alt="超分结果" />
        <p class="up-field__hint">{{ result.width }} × {{ result.height }} px · 已保存到「我的资产」</p>
        <a :href="result.url" target="_blank" rel="noopener noreferrer" class="up-link">打开原图</a>
        <button type="button" class="up-link" @click="useResultAsSource">继续超分这张</button>
        <button v-if="applyLabel" type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="busy" @click="applyResult">{{ applyLabel }}</button>
      </div>
    </div>
    <template #footer>
      <button type="button" class="up-btn" :disabled="busy" @click="requestClose">取消</button>
      <button type="button" class="up-btn up-btn--primary" :disabled="busy || !currentSource" @click="run">
        <UiIcon :name="busy ? 'loader' : 'sparkles'" :size="15" />{{ busy ? '正在超分…' : '开始超分' }}
      </button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { errorMessage, workshopApi } from '../../api'
import { toastSuccess } from '../../toast'
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'

interface UpscaleResult {
  url: string
  width: number
  height: number
  /** The URL that was actually sent to the upscaler (may be a chained result). */
  source: string
  factor: 2 | 4
}

const props = withDefaults(defineProps<{ source: string; applyLabel?: string }>(), { applyLabel: '' })
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'apply', payload: UpscaleResult): void
}>()

const currentSource = ref(props.source)
const factor = ref<2 | 4>(2)
const busy = ref(false)
const error = ref('')
const result = ref<UpscaleResult | null>(null)

function requestClose(): void {
  if (!busy.value) emit('close')
}

function useResultAsSource(): void {
  if (!result.value || busy.value) return
  currentSource.value = result.value.url
  result.value = null
  error.value = ''
}

async function run(): Promise<void> {
  if (busy.value || !currentSource.value) return
  busy.value = true
  error.value = ''
  result.value = null
  const requestSource = currentSource.value
  const requestFactor = factor.value
  try {
    const response = await fetch(requestSource, { credentials: 'include' })
    if (!response.ok) throw new Error('无法读取当前图片，请先在媒体库中确认该图片仍可访问')
    const blob = await response.blob()
    if (!blob.type.startsWith('image/')) throw new Error('当前地址不是可读取的图片文件')
    const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : 'png'
    const form = new FormData()
    form.append('image', new File([blob], `genbox-upscale.${extension}`, { type: blob.type }))
    const responseResult = await workshopApi.upscale(form, requestFactor)
    const item = responseResult.data?.[0]
    if (!item?.url) throw new Error('超分结果缺少图片地址')
    result.value = {
      url: item.url,
      width: Number(item.width) || 0,
      height: Number(item.height) || 0,
      source: requestSource,
      factor: requestFactor,
    }
    toastSuccess('超分完成，已保存到「我的资产」')
  } catch (err) {
    error.value = errorMessage(err, '超分失败，请稍后重试')
  } finally {
    busy.value = false
  }
}

/** Only the explicit click hands the result to the host (Canvas); nothing is auto-applied. */
function applyResult(): void {
  if (busy.value || !result.value) return
  emit('apply', { ...result.value })
}
</script>

<style scoped>
.up-genboxupscale { display: flex; flex-direction: column; gap: 10px; }
.up-genboxupscale__img { display: flex; justify-content: center; padding: 8px; border-radius: 8px; background: hsl(var(--muted) / .4); }
.up-genboxupscale__img img { display: block; width: auto; max-width: 100%; max-height: 290px; object-fit: contain; border-radius: 5px; }
.up-genboxupscale__field { display: flex; flex-wrap: wrap; gap: 8px 18px; margin: 0; padding: 9px 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; }
.up-genboxupscale__field legend { padding: 0 4px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxupscale__field label { display: flex; align-items: center; gap: 5px; font-size: 12px; }
.up-genboxupscale__result { display: flex; flex-direction: column; align-items: flex-start; gap: 5px; padding: 10px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .25); }
.up-genboxupscale__result img { display: block; max-width: 100%; max-height: 260px; object-fit: contain; border-radius: 5px; }
.up-genboxupscale__result button.up-link { border: 0; background: transparent; padding: 0; font: inherit; cursor: pointer; }
</style>
