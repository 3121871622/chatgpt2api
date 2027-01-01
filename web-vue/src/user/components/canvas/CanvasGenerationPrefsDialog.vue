<template>
  <AppDialog :open="open" title="生成偏好" eyebrow="CANVAS PREFERENCES" width="560px" @close="emit('close')">
    <div class="up-cworkprefs">
      <label class="up-cworkprefs__toggle">
        <input
          type="checkbox"
          :checked="normalized.useLast"
          @change="onToggle"
        />
        <span>
          <strong>新节点沿用上次成功生成参数</strong>
          <small>只影响新节点（没有模型 / 尺寸 / 张数 / 质量 metadata 的节点）；已有节点和「重试」仍使用各自原来的参数。</small>
        </span>
      </label>

      <section class="up-cworkprefs__summary" aria-label="当前记住的生成参数">
        <div class="up-cworkprefs__summaryhead">
          <h3>已记住的参数</h3>
          <span class="up-cworkprefs__badge" :class="{ 'is-on': normalized.useLast && !!remembered }">
            {{ normalized.useLast ? (remembered ? '已开启' : '已开启 · 待记住') : '已关闭' }}
          </span>
        </div>
        <template v-if="remembered">
          <dl class="up-cworkprefs__grid">
            <dt>模型</dt>
            <dd class="up-cworkprefs__model">{{ remembered.model }}</dd>
            <dt>尺寸</dt>
            <dd>{{ remembered.size || '自动' }}</dd>
            <dt>张数</dt>
            <dd>{{ remembered.count }} 张</dd>
            <dt>质量</dt>
            <dd>{{ qualityLabel }}</dd>
          </dl>
          <p class="up-cworkprefs__state" role="status">
            {{ normalized.useLast
              ? '下次打开新节点的生成面板时会自动带入这些参数（仍可在面板里修改）。'
              : '参数会继续保留，但不会带入新节点；重新勾选上方开关即可恢复沿用。' }}
          </p>
        </template>
        <p v-else class="up-cworkprefs__empty" role="status">
          {{ normalized.useLast
            ? '开关已开启，但还没有记住任何参数；下一次成功生成后会开始记住，并带入之后的新节点。'
            : '还没有记住任何参数。成功生成一次图片后，会自动记住当时实际使用的模型、尺寸、张数和质量；失败或取消不会写入。' }}
        </p>
        <button
          type="button"
          class="up-btn up-btn--sm up-cworkprefs__clear"
          :disabled="!remembered"
          @click="clearRemembered"
        >清除已记住的参数</button>
      </section>

      <p class="up-field__hint">
        修改即时保存，没有单独的「保存」按钮；关闭或按 Esc 只关闭对话框。此设置只改变生成面板的默认值，不会调用模型、发起生成请求或计费。清除只移除已记住的参数，保留上方开关状态。偏好按当前账号分别保存在本机浏览器，切换账号不会互相沿用。
      </p>
    </div>
    <template #footer>
      <button type="button" class="up-btn" @click="emit('close')">关闭</button>
    </template>
  </AppDialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import AppDialog from '../AppDialog.vue'
import {
  canvasGenerationQualityLabel,
  normalizeCanvasGenerationPreferences,
  type CanvasGenerationPreferences,
} from '../../canvas/generationPreferences'

const props = defineProps<{
  open: boolean
  prefs: CanvasGenerationPreferences
}>()

const emit = defineEmits<{
  (event: 'close'): void
  (event: 'update:prefs', value: CanvasGenerationPreferences): void
}>()

const normalized = computed(() => normalizeCanvasGenerationPreferences(props.prefs))
const remembered = computed(() => normalized.value.last || null)
const qualityLabel = computed(() => canvasGenerationQualityLabel(remembered.value?.quality))

function onToggle(event: Event): void {
  const checked = event.target instanceof HTMLInputElement && event.target.checked
  const current = normalized.value
  // Instant save: emit only; the view persists under the signed-in uid.
  emit('update:prefs', current.last ? { useLast: checked, last: current.last } : { useLast: checked })
}

function clearRemembered(): void {
  if (!remembered.value) return
  // Clear only `last`; keep the useLast toggle so the next success can be
  // remembered and reused without re-enabling the preference.
  emit('update:prefs', { useLast: normalized.value.useLast })
}
</script>

<style scoped>
.up-cworkprefs { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.up-cworkprefs__toggle { display: flex; align-items: flex-start; gap: 9px; padding: 10px 11px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--muted) / .28); cursor: pointer; }
.up-cworkprefs__toggle input { flex: none; width: 16px; height: 16px; margin: 1px 0 0; accent-color: hsl(var(--primary)); cursor: pointer; }
.up-cworkprefs__toggle span { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.up-cworkprefs__toggle strong { font-size: 12px; line-height: 1.5; }
.up-cworkprefs__toggle small { color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; overflow-wrap: anywhere; }
.up-cworkprefs__summary { display: flex; flex-direction: column; align-items: flex-start; gap: 9px; min-width: 0; padding: 11px 12px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--card)); }
.up-cworkprefs__summaryhead { display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; min-width: 0; }
.up-cworkprefs__summaryhead h3 { margin: 0; font-size: 12px; font-weight: 600; }
.up-cworkprefs__badge { flex: none; padding: 1px 7px; border: 1px solid hsl(var(--border)); border-radius: 99px; color: hsl(var(--muted-foreground)); font-size: 10px; white-space: nowrap; }
.up-cworkprefs__badge.is-on { border-color: hsl(var(--primary) / .35); background: hsl(var(--primary) / .1); color: hsl(var(--primary)); }
.up-cworkprefs__grid { display: grid; grid-template-columns: 52px minmax(0, 1fr); gap: 5px 10px; width: 100%; margin: 0; }
.up-cworkprefs__grid dt { color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.6; }
.up-cworkprefs__grid dd { min-width: 0; margin: 0; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.up-cworkprefs__model { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; word-break: break-all; }
.up-cworkprefs__state, .up-cworkprefs__empty { width: 100%; margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.65; overflow-wrap: anywhere; }
.up-cworkprefs__empty { padding: 10px 11px; border: 1px dashed hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .22); }
.up-cworkprefs__clear { flex: none; }
.up-cworkprefs > .up-field__hint { margin: 0; overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .up-cworkprefs__summary { padding: 10px; }
  .up-cworkprefs__grid { grid-template-columns: 1fr; gap: 1px; }
  .up-cworkprefs__grid dd { margin-bottom: 5px; }
  .up-cworkprefs__grid dd:last-child { margin-bottom: 0; }
  .up-cworkprefs__clear { width: 100%; }
}
</style>
