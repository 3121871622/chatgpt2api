<template>
  <span class="up-genboxactions">
    <button
      type="button"
      class="up-btn up-btn--sm"
      :disabled="!!preparing"
      title="基于这张图生成新变体（按所选模型计费）"
      @click="openVariant"
    >变体</button>
    <button
      type="button"
      class="up-btn up-btn--sm"
      :disabled="!!preparing"
      title="本地 2×/4× 超分，不扣额度"
      @click="openUpscale"
    >超分</button>
    <button
      type="button"
      class="up-btn up-btn--sm"
      :disabled="!!preparing"
      title="以这张图为底图继续扩图"
      @click="openExpand"
    >{{ preparing === 'expand' ? '准备中…' : '扩图' }}</button>
    <GenBoxVariantDialog
      v-if="variantOpen"
      :source="variantSource"
      :source-model="model || ''"
      :default-prompt="prompt || ''"
      @close="variantOpen = false"
    />
    <GenBoxUpscaleDialog v-if="upscaleOpen" :source="url" @close="upscaleOpen = false" />
  </span>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { errorMessage, workshopApi } from '../../api'
import { toastError } from '../../toast'
import GenBoxUpscaleDialog from './GenBoxUpscaleDialog.vue'
import GenBoxVariantDialog from './GenBoxVariantDialog.vue'

const props = withDefaults(defineProps<{
  url: string
  prompt?: string
  model?: string
}>(), { prompt: '', model: '' })

const router = useRouter()
const variantOpen = ref(false)
const variantSource = ref('')
const upscaleOpen = ref(false)
const preparing = ref<'' | 'variant' | 'expand'>('')
let preparedUrl = ''
let preparedForUrl = ''

watch(
  () => props.url,
  () => {
    preparedUrl = ''
    preparedForUrl = ''
    variantOpen.value = false
    upscaleOpen.value = false
  },
)

function isObjectUrl(value: string): boolean {
  return /^(blob:|data:)/i.test(value.trim())
}

/**
 * Cutout results live in a blob: URL that the server cannot fetch. Upload the
 * exact result bytes once to get a session-owned /images/ address for the
 * model-backed variant / expand flows. Uploads never call a model or charge.
 */
async function ensureServerUrl(): Promise<string> {
  const url = props.url.trim()
  if (!url) throw new Error('缺少图片地址')
  if (!isObjectUrl(url)) return url
  if (preparedUrl && preparedForUrl === url) return preparedUrl
  const response = await fetch(url)
  if (!response.ok) throw new Error('无法读取当前图片，请重新生成后再试')
  const blob = await response.blob()
  if (!blob.type.startsWith('image/')) throw new Error('当前内容不是可读取的图片文件')
  const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type === 'image/webp' ? 'webp' : 'png'
  const form = new FormData()
  form.append('image', new File([blob], `genbox-result.${extension}`, { type: blob.type }))
  const uploaded = await workshopApi.uploadImage(form)
  if (!uploaded?.url) throw new Error('图片上传失败，请稍后重试')
  // Another cutout/edit result may have replaced this card's image while the
  // upload was in flight. Do not attach the old upload to the new image or let
  // the next variant/expand silently use the previous picture.
  if (props.url.trim() !== url) throw new Error('图片已切换，请重新点击操作')
  preparedUrl = uploaded.url
  preparedForUrl = url
  return preparedUrl
}

async function openVariant(): Promise<void> {
  if (preparing.value) return
  preparing.value = 'variant'
  try {
    variantSource.value = await ensureServerUrl()
    variantOpen.value = true
  } catch (err) {
    toastError(errorMessage(err, '无法准备变体参考图，请稍后重试'))
  } finally {
    preparing.value = ''
  }
}

function openUpscale(): void {
  if (preparing.value || !props.url) return
  upscaleOpen.value = true
}

async function openExpand(): Promise<void> {
  if (preparing.value) return
  preparing.value = 'expand'
  try {
    const source = await ensureServerUrl()
    await router.push({ path: '/genbox/expand', query: { from: source } })
  } catch (err) {
    toastError(errorMessage(err, '无法打开扩图页，请稍后重试'))
  } finally {
    preparing.value = ''
  }
}
</script>

<style scoped>
.up-genboxactions { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 5px; min-width: 0; }
</style>
