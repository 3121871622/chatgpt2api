<template>
  <AppDialog
    :open="open"
    title="对比所选"
    :eyebrow="`GENBOX · 本地并排对比 · ${items.length} 张`"
    width="1180px"
    @close="emit('close')"
  >
    <div class="up-genboxcompare">
      <p class="up-genboxcompare__lede">
        按媒体库列表顺序并排查看 {{ items.length }} 张图片。仅本地读取，不调用模型、不保存新记录、不扣费。
      </p>
      <div
        class="up-genboxcompare__grid"
        :class="`up-genboxcompare__grid--${items.length}`"
        aria-label="所选图片并排对比"
      >
        <article
          v-for="(item, index) in items"
          :key="item.id"
          class="up-genboxcompare__card"
          :aria-label="`第 ${index + 1} 张：${genboxSourceLabel(item.source)}，${item.model}`"
        >
          <header class="up-genboxcompare__head">
            <span class="up-genboxcompare__index">第 {{ index + 1 }} 张</span>
            <span class="up-genboxcompare__source">{{ genboxSourceLabel(item.source) }}</span>
          </header>

          <a
            class="up-genboxcompare__image"
            :href="item.url"
            target="_blank"
            rel="noopener noreferrer"
            :title="`在新窗口查看第 ${index + 1} 张原图`"
            :aria-label="`在新窗口查看第 ${index + 1} 张原图`"
          >
            <img :src="item.url" :alt="`第 ${index + 1} 张原图：${item.model}`" loading="lazy" />
          </a>

          <div class="up-genboxcompare__meta">
            <span class="up-genboxcompare__model up-mono" :title="item.model">{{ item.model }}</span>
            <time class="up-genboxcompare__time" :datetime="isoTime(item.createdAt)">{{ createdAtLabel(item.createdAt) }}</time>
          </div>

          <div class="up-genboxcompare__promptblock">
            <div class="up-genboxcompare__prompthead">
              <span class="up-genboxcompare__promptlabel">提示词</span>
              <button
                type="button"
                class="up-btn up-btn--sm"
                :aria-label="`复制第 ${index + 1} 张的提示词`"
                @click="copyPrompt(item)"
              ><UiIcon name="copy" :size="14" />复制提示词</button>
            </div>
            <p
              class="up-genboxcompare__prompt"
              tabindex="0"
              :aria-label="`第 ${index + 1} 张的提示词（可滚动）`"
            >{{ item.prompt || '（这条记录没有提示词）' }}</p>
          </div>

          <footer class="up-genboxcompare__foot">
            <RouterLink :to="{ path: '/genbox/edit', query: { from: item.url } }" class="up-btn up-btn--sm">去改图</RouterLink>
            <a class="up-btn up-btn--sm" :href="item.url" target="_blank" rel="noopener noreferrer">
              <UiIcon name="external-link" :size="14" />查看原图
            </a>
          </footer>
        </article>
      </div>
    </div>
    <template #footer>
      <span class="up-genboxcompare__footnote">纯本地对比，不调用模型、不保存新记录、不扣费；关闭后仍保留已勾选的图片。</span>
      <button type="button" class="up-btn" @click="emit('close')">关闭</button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import AppDialog from '../AppDialog.vue'
import UiIcon from '../UiIcon.vue'
import { copyText } from '../../clipboard'
import { toastError, toastSuccess } from '../../toast'
import { genboxSourceLabel, type GenBoxCompareItem } from './genboxCompare'

defineProps<{ open: boolean; items: GenBoxCompareItem[] }>()
const emit = defineEmits<{ (event: 'close'): void }>()

function createdAtLabel(value: number): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleString('zh-CN')
}

function isoTime(value: number): string | undefined {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? undefined : date.toISOString()
}

async function copyPrompt(item: GenBoxCompareItem): Promise<void> {
  const text = item.prompt || ''
  if (!text) {
    toastError('这条记录没有可复制的提示词')
    return
  }
  if (await copyText(text)) toastSuccess('提示词已复制')
  else toastError('复制失败，请手动选择提示词')
}
</script>

<style scoped>
.up-genboxcompare { display: flex; flex-direction: column; gap: 10px; }
.up-genboxcompare__lede { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; line-height: 1.6; }
.up-genboxcompare__grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 10px; align-items: start; }
.up-genboxcompare__grid--2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.up-genboxcompare__grid--3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.up-genboxcompare__grid--4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.up-genboxcompare__card { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 10px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .22); }
.up-genboxcompare__head { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; }
.up-genboxcompare__index { color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 600; font-variant-numeric: tabular-nums; }
.up-genboxcompare__source { display: inline-flex; align-items: center; min-height: 22px; padding: 2px 7px; border-radius: 999px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.4; }
.up-genboxcompare__image { display: block; aspect-ratio: 4 / 3; overflow: hidden; border: 1px solid hsl(var(--border) / .7); border-radius: 8px; background: hsl(var(--muted)); transition: border-color .14s ease; }
.up-genboxcompare__image:hover { border-color: hsl(var(--primary)); }
.up-genboxcompare__image img { display: block; width: 100%; height: 100%; object-fit: contain; }
.up-genboxcompare__meta { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 4px 8px; min-width: 0; }
.up-genboxcompare__model { min-width: 0; font-size: 12px; overflow-wrap: anywhere; }
.up-genboxcompare__time { color: hsl(var(--muted-foreground)); font-size: 11px; white-space: nowrap; }
.up-genboxcompare__promptblock { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.up-genboxcompare__prompthead { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px; }
.up-genboxcompare__promptlabel { color: hsl(var(--muted-foreground)); font-size: 11px; font-weight: 600; }
.up-genboxcompare__prompt { margin: 0; padding: 8px 9px; max-height: min(30vh, 260px); overflow: auto; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--card)); font-size: 12px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
.up-genboxcompare__prompt:focus-visible { outline: 2px solid hsl(var(--ring) / .7); outline-offset: 1px; }
.up-genboxcompare__foot { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: auto; padding-top: 6px; border-top: 1px dashed hsl(var(--border)); }
.up-genboxcompare__footnote { flex: 1 1 240px; margin-right: auto; align-self: center; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
@media (max-width: 1000px) {
  .up-genboxcompare__grid--4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 760px) {
  .up-genboxcompare__grid--3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .up-genboxcompare__grid--2, .up-genboxcompare__grid--3, .up-genboxcompare__grid--4 { grid-template-columns: minmax(0, 1fr); }
}
</style>
