<template>
  <div class="up-view up-genboxedit">
    <ImageDropOverlay :visible="dropDragging" />
    <PageHead eyebrow="图像工坊 · 精准改图" title="图像工坊 · 精准改图">
      <template #actions>
        <RouterLink to="/genbox/library" class="up-btn">媒体库</RouterLink>
        <RouterLink to="/genbox/expand" class="up-btn">扩图</RouterLink>
        <RouterLink to="/genbox/cutout" class="up-btn">抠图</RouterLink>
        <RouterLink to="/genbox" class="up-btn"><UiIcon name="arrow-left" :size="15" />多模型对比</RouterLink>
        <RouterLink to="/workshop" class="up-btn">创意工坊</RouterLink>
      </template>
      上传一张底图，描述要怎么改；生成后保留「原图 / 结果」并排版本。可打开「编号批注」在图上点选修改位置。箭头/矩形等绘图批注、扩图、抠图继续迁入本菜单。
    </PageHead>

    <div v-if="modelsError" class="up-alert up-alert--warning up-mb16" role="alert"><UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ modelsError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></div></div>

    <div class="up-genboxedit__historybar" aria-label="编辑历史">
      <span class="up-field__hint">撤销范围：修改要求、批注、图形、改图版本与本地裁剪 / 旋转 / 翻转；快捷键 Ctrl/⌘+Z 撤销，Ctrl/⌘+Shift+Z 或 Ctrl+Y 重做。</span>
      <div class="up-genboxedit__historyactions">
        <button type="button" class="up-btn up-btn--sm" data-history-action="undo" :disabled="!canUndo" aria-keyshortcuts="Control+Z Meta+Z" @click="undoHistory">撤销</button>
        <button type="button" class="up-btn up-btn--sm" data-history-action="redo" :disabled="!canRedo" aria-keyshortcuts="Control+Shift+Z Control+Y" @click="redoHistory">重做</button>
      </div>
    </div>

    <div class="up-genboxedit__grid">
      <section class="up-card up-genboxedit__form">
        <div class="up-sectionhead"><div><p class="up-kicker">SOURCE IMAGE</p><h2>底图与修改要求</h2></div><span class="up-field__hint">单张图片 ≤50MB</span></div>
        <div class="up-genboxedit__drop" :class="{ 'is-annotating': annotationMode }" @click="addAnnotation">
          <div
            v-if="sourcePreview"
            class="up-genboxedit__stage"
            :class="{ 'is-drawing': annotationMode && drawTool !== 'pin', 'is-annotating': annotationMode, 'is-erasing': annotationMode && drawTool === 'eraser' }"
            @pointerdown="startShape"
            @pointermove="moveShape"
            @pointerup="endShape"
            @pointercancel="endShape"
          >
            <img :src="sourcePreview" alt="待修改的底图" @load="onSourceImageLoad" />
            <svg v-if="allShapes.length" class="up-genboxedit__shapes" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              <defs>
                <marker id="genbox-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 z" fill="#e11d48" /></marker>
              </defs>
              <template v-for="shape in allShapes" :key="shape.id">
                <g
                  class="up-genboxedit__shapehit"
                  :class="{ 'is-passthrough': annotationMode && drawTool === 'eraser' }"
                  :data-shape-id="shape.id"
                  :data-shape-type="shape.type"
                  @pointerdown.stop="onShapePointerDown(shape, $event)"
                  @click.stop
                >
                  <rect v-if="shape.type === 'rect'" :x="Math.min(shape.x1, shape.x2)" :y="Math.min(shape.y1, shape.y2)" :width="Math.abs(shape.x2 - shape.x1)" :height="Math.abs(shape.y2 - shape.y1)" />
                  <ellipse v-else-if="shape.type === 'ellipse'" :cx="(shape.x1 + shape.x2) / 2" :cy="(shape.y1 + shape.y2) / 2" :rx="Math.abs(shape.x2 - shape.x1) / 2" :ry="Math.abs(shape.y2 - shape.y1) / 2" />
                  <line v-else-if="shape.type === 'arrow'" :x1="shape.x1" :y1="shape.y1" :x2="shape.x2" :y2="shape.y2" marker-end="url(#genbox-arrow)" />
                  <polyline v-else :points="(shape.points || []).map((p) => `${p[0]},${p[1]}`).join(' ')" />
                </g>
              </template>
            </svg>
            <div v-if="shapeTextLabels.length" class="up-genboxedit__shapelabels" aria-hidden="true">
              <span v-for="label in shapeTextLabels" :key="label.id" class="up-genboxedit__shapelabel" :style="label.style">{{ label.text }}</span>
            </div>
            <div v-if="showShapeHandles && selectedShapeBounds" class="up-genboxedit__handles" aria-label="形状缩放控制点" @click.stop>
              <span class="up-genboxedit__selectionbox" :style="selectionBoxStyle"></span>
              <button
                v-for="handle in SHAPE_HANDLES"
                :key="handle"
                type="button"
                class="up-genboxedit__handle"
                :class="`is-${handle}`"
                :style="handleStyle(handle)"
                :data-handle="handle"
                :aria-label="`形状批注缩放：${handleName(handle)}`"
                @pointerdown.stop.prevent="startResize(handle, $event)"
              />
            </div>
            <div v-if="annotations.length" class="up-genboxedit__pins" aria-hidden="true">
              <span v-for="(annotation, index) in annotations" :key="annotation.id" :style="{ left: `${annotation.x}%`, top: `${annotation.y}%` }">{{ index + 1 }}</span>
            </div>
          </div>
          <div v-if="!sourcePreview" class="up-genboxedit__placeholder"><UiIcon name="image" :size="28" /><span>还没有底图</span></div>
        </div>
        <div class="up-genboxedit__pickrow">
          <label class="up-btn up-btn--sm up-genboxedit__pick" for="genbox-edit-file"><UiIcon name="image" :size="14" />选择底图</label>
          <input id="genbox-edit-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" class="up-genboxedit__file" @change="pickFile" />
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': annotationMode }" :disabled="!sourcePreview" @click.stop="toggleAnnotation"><UiIcon name="plus" :size="14" />{{ annotationMode ? '退出批注' : '开启批注' }}</button>
          <span class="up-field__hint">{{ sourceName || (sourceUrl ? '当前底图来自上一张结果' : '支持 PNG / JPG / WebP / GIF') }}</span>
        </div>
        <div class="up-genboxedit__localbar" role="group" aria-label="本地底图编辑（不调用模型、不扣费）">
          <span class="up-genboxedit__localtag"><UiIcon name="image" :size="14" />本地编辑</span>
          <button type="button" class="up-btn up-btn--sm" :disabled="!sourcePreview || running" title="本地裁剪当前底图，不调用模型、不扣费" @click.stop="openCropDialog">裁剪</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!sourcePreview || running" title="本地旋转或翻转当前底图，不调用模型、不扣费" @click.stop="openTransformDialog">旋转 / 翻转</button>
          <button v-if="canRestoreSource" type="button" class="up-btn up-btn--sm" :disabled="running" title="回到本次底图最初的图片（可用撤销恢复刚才的编辑）" @click.stop="restoreSourceOrigin">恢复原图</button>
          <span class="up-field__hint">本地处理，不扣费<span v-if="sourceDims"> · 当前 {{ sourceDims.width }} × {{ sourceDims.height }} px</span></span>
        </div>
        <div v-if="sourcePreview" class="up-genboxedit__erasebar" role="group" aria-label="AI 消除">
          <button
            type="button"
            class="up-btn up-btn--sm"
            :class="{ 'up-btn--primary': !!eraseDraft }"
            :disabled="running || eraseLoading"
            :aria-busy="eraseLoading"
            :title="eraseDraft ? '重新打开蒙版编辑器，调整已涂抹的消除区域' : '在底图上圈选要移除的对象；应用蒙版并确认后才会调用模型'"
            data-erase-entry="source"
            @click="openEraseEditor()"
          >
            <UiIcon :name="eraseLoading ? 'loader' : 'sparkles'" :size="14" />{{ eraseLoading ? '读取底图…' : 'AI 消除' }}
          </button>
          <span class="up-field__hint">圈选要移除的对象；应用蒙版并点「开始消除」后才会上传并计费。</span>
        </div>
        <div v-if="eraseError" class="up-alert up-alert--warning" role="alert" data-erase-error><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ eraseError }}</div></div>
        <section v-if="eraseDraft" class="up-genboxedit__erasepanel" aria-label="AI 消除确认" data-erase-panel>
          <div class="up-genboxedit__erasehead">
            <div>
              <p class="up-kicker">AI ERASE · 确认后才计费</p>
              <h3>AI 消除（蒙版已就绪）</h3>
            </div>
            <button type="button" class="up-linkbtn" :disabled="running || eraseBusy || eraseLoading" @click="clearEraseDraft">清除蒙版</button>
          </div>
          <div class="up-genboxedit__erasepreviews">
            <figure>
              <img :src="eraseDraft.sourcePreview" alt="AI 消除底图" />
              <figcaption>底图</figcaption>
            </figure>
            <figure>
              <img :src="eraseDraft.maskPreview" alt="AI 消除蒙版（透明区域将被重绘）" />
              <figcaption>蒙版 · 透明 = 重绘</figcaption>
            </figure>
          </div>
          <p class="up-field__hint">蒙版已应用但尚未调用模型：只有点击「开始消除」才会把当前底图 + 蒙版提交到图像编辑接口并计费。</p>
          <label for="genbox-erase-prompt" class="up-label">消除要求 <span class="up-required">*</span></label>
          <textarea
            id="genbox-erase-prompt"
            v-model="erasePrompt"
            class="up-textarea"
            rows="3"
            :maxlength="ERASE_PROMPT_MAX"
            placeholder="说明要移除什么、背景如何补全"
            :disabled="eraseBusy"
          ></textarea>
          <div class="up-genboxedit__erasecontrols">
            <label>消除模型
              <select v-model="eraseModel" class="up-input" :disabled="eraseBusy">
                <option v-for="item in eraseModels" :key="item.model" :value="item.model">{{ item.display_name || item.model }} · {{ priceText(item) }}</option>
              </select>
            </label>
            <label>质量
              <select v-model="eraseQuality" class="up-input" :disabled="eraseBusy">
                <option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option>
              </select>
            </label>
            <label>尺寸
              <select v-model="eraseSize" class="up-input" :disabled="eraseBusy">
                <option v-for="option in eraseSizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
              </select>
            </label>
          </div>
          <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取支持图片编辑的模型…</p>
          <p v-else-if="imageModelsLoaded && !eraseModels.length" class="up-field__hint">当前分组没有支持蒙版局部重绘的图片模型，无法提交 AI 消除。</p>
          <p class="up-field__hint">{{ eraseBillingHint }}</p>
          <p class="up-field__hint">使用当前账号余额计费；调用失败不扣费（以平台调用账单为准）。只上传当前底图和蒙版，页面上的红色批注不会发送。</p>
          <div v-if="eraseBlock" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ eraseBlock }}</div></div>
          <div class="up-genboxedit__eraseactions">
            <button type="button" class="up-btn up-btn--sm" :disabled="running || eraseBusy || eraseLoading" @click="openEraseEditor()">重新涂抹</button>
            <button type="button" class="up-btn up-btn--primary" :disabled="!!eraseBlock || running || eraseBusy || eraseLoading" data-erase-confirm @click="startErase">
              <UiIcon :name="eraseBusy ? 'loader' : 'sparkles'" :size="16" />{{ eraseBusy ? '正在消除…' : '开始消除' }}
            </button>
          </div>
        </section>
        <div v-if="annotationMode" class="up-genboxedit__tools">
          <button v-for="tool in drawTools" :key="tool.id" type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': drawTool === tool.id }" @click.stop="drawTool = tool.id">{{ tool.label }}</button>
          <span style="flex: 1 1 auto"></span>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canUndo" @click="undoHistory">撤销</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canRedo" @click="redoHistory">重做</button>
        </div>
        <p v-if="annotationMode" class="up-field__hint">拖拽图形可移动；选中后拖 8 个控制点可缩放。橡皮会擦除经过的图形，但不会删除文字批注。图形文字会随标注一起发送并导出。</p>
        <div v-if="annotations.length || shapes.length" class="up-genboxedit__annotationlist">
          <div v-for="(annotation, index) in annotations" :key="annotation.id" class="up-genboxedit__annotationrow">
            <span class="up-genboxedit__pin">{{ index + 1 }}</span>
            <input v-model="annotation.text" class="up-input" maxlength="240" :aria-label="`第 ${index + 1} 处批注文字`" :placeholder="`第 ${index + 1} 处要怎么改？`" />
            <button type="button" class="up-linkbtn" @click="removeAnnotation(annotation.id)">移除</button>
          </div>
          <div v-if="shapes.length" class="up-genboxedit__shapelist">
            <div
              v-for="(shape, index) in shapes"
              :key="shape.id"
              class="up-genboxedit__annotationrow"
              :class="{ 'is-selected': shape.id === selectedShapeId }"
              :data-shape-id="shape.id"
              @focusin="selectShape(shape.id)"
            >
              <span class="up-genboxedit__shapetype">{{ shapeToolLabel(shape) }} {{ index + 1 }}</span>
              <input
                v-model="shape.text"
                class="up-input"
                maxlength="240"
                :aria-label="`${shapeToolLabel(shape)}批注 ${index + 1} 的文字`"
                :placeholder="shapeTextPlaceholder(shape)"
              />
              <button type="button" class="up-linkbtn" @click="selectShape(shape.id)">选中</button>
              <button type="button" class="up-linkbtn" @click="removeShape(shape.id)">移除</button>
            </div>
          </div>
          <p v-if="shapes.length" class="up-field__hint">图形批注 {{ shapes.length }} 个（红框/椭圆/箭头/笔迹会一起发给模型，文字会随标注导出）</p>
          <button type="button" class="up-linkbtn" @click="clearMarks">清除全部批注</button>
        </div>
        <div class="up-genboxedit__prompthead">
          <label for="genbox-edit-prompt" class="up-label">修改要求 <span class="up-required">*</span></label>
          <button type="button" class="up-btn up-btn--sm" :disabled="assistBusy || !prompt.trim() || !chatModelAvailable" @click="enhancePrompt">
            <UiIcon :name="assistBusy ? 'loader' : 'sparkles'" :size="14" />{{ assistBusy ? '优化中…' : '让助手优化修改要求' }}
          </button>
        </div>
        <p v-if="chatModelsLoading && !chatModels.length" class="up-field__hint">正在读取可用文本模型…</p>
        <p v-else-if="chatModelsLoaded && !chatModels.length && !chatModelsError" class="up-field__hint">{{ chatModelsEmptyMessage }}</p>
        <textarea id="genbox-edit-prompt" v-model="prompt" class="up-textarea" rows="4" maxlength="50000" placeholder="例如：把背景换成黄昏的海边，保留人物和构图不变"></textarea>
        <CreativeGroupSelect />
        <div class="up-genboxedit__controls">
          <label>模型
            <select v-model="model" class="up-input"><option v-for="m in imageModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option></select>
          </label>
          <label>质量
            <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select>
          </label>
        </div>
        <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取支持图片编辑的模型…</p>
        <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
        <div class="up-genboxedit__foot">
          <span class="up-field__hint">使用当前账号余额计费，失败不扣费；助手优化按文本模型 token 计费。</span>
          <button type="button" class="up-btn up-btn--primary" :disabled="running || eraseLoading || !prompt.trim() || !modelAvailable || (!sourceFile && !sourceUrl)" @click="generate">
            <UiIcon :name="running ? 'loader' : 'sparkles'" :size="16" />{{ running ? (eraseBusy ? '正在消除…' : '正在改图…') : '生成改图' }}
          </button>
        </div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
      </section>

      <section class="up-card up-genboxedit__versions" aria-label="改图版本对比">
        <div class="up-sectionhead"><div><p class="up-kicker">VERSION COMPARE</p><h2>版本对比</h2></div><span v-if="versions.length" class="up-field__hint">共 {{ versions.length }} 个版本</span><button v-if="versions.length" type="button" class="up-btn up-btn--sm" :disabled="running" @click="clearVersions">清空历史</button></div>
        <div v-if="!versions.length" class="up-genboxedit__empty"><UiIcon name="sparkles" :size="28" /><strong>还没有改图结果</strong><span>选择底图、写清修改要求，点「生成改图」后这里会出现原图 / 结果并排版本。</span></div>
        <template v-else>
          <div class="up-genboxedit__compare">
            <figure>
              <img v-if="latest.before" :src="latest.before" alt="改图前原图" />
              <div v-else class="up-genboxedit__imgmissing"><UiIcon name="image" :size="24" /><span>原图未保留</span></div>
              <figcaption>改图前</figcaption>
            </figure>
            <figure>
              <img v-if="latest.after" :src="latest.after" alt="改图后结果" />
              <div v-else class="up-genboxedit__imgmissing"><UiIcon name="image" :size="24" /><span>结果图未保留</span></div>
              <figcaption>改图后 · {{ latest.model }}</figcaption>
            </figure>
          </div>
          <p class="up-genboxedit__lastprompt">{{ latest.prompt }}</p>
          <div class="up-genboxedit__versionactions">
            <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="!latest.after" @click="useAsSource(latest.after)">以此结果继续改图</button>
            <button type="button" class="up-btn up-btn--sm" :disabled="!latest.after" @click="saveLatest">存入媒体库</button>
            <button v-if="latest.after" type="button" class="up-btn up-btn--sm" :disabled="running || eraseLoading" title="以此结果为新底图，圈选并移除对象" data-erase-entry="version" @click="eraseFromVersion(latest.after)">AI 消除</button>
            <a v-if="latest.after" :href="latest.after" target="_blank" rel="noopener noreferrer" class="up-btn up-btn--sm">打开结果原图</a>
            <span v-if="latest.after" class="up-genboxedit__reuselabel">二次创作</span>
            <GenBoxImageActions v-if="latest.after" :url="latest.after" :prompt="latest.prompt" :model="latest.model" />
          </div>
          <details v-if="versions.length > 1" class="up-genboxedit__history">
            <summary>历史版本（{{ versions.length }}）</summary>
            <div class="up-genboxedit__historylist">
              <button v-for="(version, index) in versions" :key="version.id" type="button" class="up-genboxedit__historyitem" :class="{ 'is-active': version.id === latest.id }" @click="selectVersion(version.id)">
                <img v-if="version.after" :src="version.after" :alt="`版本 ${versions.length - index}`" /><span v-else class="up-genboxedit__historymissing">无图</span><span>V{{ versions.length - index }}</span>
              </button>
            </div>
          </details>
        </template>
      </section>
    </div>
    <GenBoxCropDialog
      v-if="cropOpen && sourcePreview"
      :source="sourcePreview"
      :source-name="sourceName"
      @close="closeCropDialog"
      @apply="applyCropResult"
    />
    <GenBoxTransformDialog
      v-if="transformOpen && sourcePreview"
      :source="sourcePreview"
      @close="closeTransformDialog"
      @apply="applyTransformResult"
    />
    <KlongMaskEditor
      :open="eraseOpen"
      :reference-file="eraseEditor?.sourceFile || null"
      :existing-mask="eraseDraft?.mask || null"
      title="AI 消除 · 圈选要移除的区域"
      eyebrow="GENBOX · AI 消除"
      @close="closeEraseEditor"
      @apply="applyEraseMask"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import KlongMaskEditor from '../components/KlongMaskEditor.vue'
import GenBoxCropDialog from '../components/genbox/GenBoxCropDialog.vue'
import GenBoxImageActions from '../components/genbox/GenBoxImageActions.vue'
import GenBoxTransformDialog from '../components/genbox/GenBoxTransformDialog.vue'
import ImageDropOverlay from '../components/ImageDropOverlay.vue'
import {
  GENBOX_ERASE_DEFAULT_PROMPT,
  GENBOX_ERASE_PROMPT_MAX,
  genboxEraseBlockReason,
  genboxEraseForm,
  genboxEraseLoadSourceFile,
  genboxEraseSwitchVersionSource,
} from '../components/genbox/genboxErase'
import type { LocalImageEditResult } from '../components/genbox/genboxImageOps'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopApi } from '../api'
import { describeImageDropResult } from '../composables/imageDrop'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { normalizeModelCapabilities } from '../composables/useModelCapabilities'
import { useImageFileDrop } from '../composables/useImageFileDrop'
import { GENBOX_EDIT_ACTIVE_KEY, GENBOX_EDIT_VERSIONS_KEY, readCreativeItem, writeCreativeItem } from '../creativeStorage'
import { effectivePriceCents, formatMoney, priceIsFree, priceText, priceUnitShort } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { MAX_STORED_EDIT_VERSIONS, persistableImageUrl, readStoredHistoryArray, writeStoredHistoryArray } from '../genboxHistory'
import { useUserAuthStore } from '../stores/auth'
import { toastError, toastSuccess } from '../toast'

const route = useRoute()

type EditVersion = { id: string; before: string; after: string; prompt: string; model: string; at: number }
type Annotation = { id: string; x: number; y: number; text: string }
type ShapeType = 'rect' | 'ellipse' | 'arrow' | 'brush'
type DrawTool = 'pin' | ShapeType | 'eraser'
type DrawShape = { id: string; type: ShapeType; x1: number; y1: number; x2: number; y2: number; points?: number[][]; text?: string }
type ShapeHandle = 'nw' | 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w'
type ShapeBounds = { left: number; top: number; right: number; bottom: number }
type Point = { x: number; y: number }
type EditSnapshot = { prompt: string; annotations: Annotation[]; shapes: DrawShape[]; versions: EditVersion[]; activeId: string; sourceId: string }
type SourceState = { id: string; file: File | null; url: string; preview: string; objectUrl: string; name: string }
/** One "AI 消除" selection: the bytes painted on and the frozen version.before value. */
type EraseSource = { sourceId: string; sourceFile: File; sourcePreview: string; sourceUrl: string; before: string }
type EraseDraft = EraseSource & { mask: File; maskPreview: string }
type ShapeInteraction =
  | { kind: 'move'; shapeId: string; startPoint: Point; startShape: DrawShape; bounds: ShapeBounds; captureEl: Element | null }
  | { kind: 'resize'; shapeId: string; handle: ShapeHandle; startPoint: Point; startShape: DrawShape; bounds: ShapeBounds; captureEl: Element | null }
const SHAPE_HANDLES: ShapeHandle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']
const HANDLE_NAMES: Record<ShapeHandle, string> = { nw: '左上', n: '上', ne: '右上', e: '右', se: '右下', s: '下', sw: '左下', w: '左' }
const drawTools: { id: DrawTool; label: string }[] = [
  { id: 'pin', label: '编号' }, { id: 'rect', label: '矩形' }, { id: 'ellipse', label: '椭圆' },
  { id: 'arrow', label: '箭头' }, { id: 'brush', label: '画笔' }, { id: 'eraser', label: '橡皮' },
]
const model = ref('')
const prompt = ref('')
const quality = ref('auto')
const chatModel = ref('')
const assistBusy = ref(false)
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
} = useCreativeCatalog('image.edit', model)
const {
  items: chatModels,
  loading: chatModelsLoading,
  error: chatModelsError,
  loaded: chatModelsLoaded,
  emptyMessage: chatModelsEmptyMessage,
  reload: reloadChatModels,
} = useCreativeCatalog('chat.complete', chatModel)
const modelsError = computed(() => imageModelsError.value || chatModelsError.value || '')
const modelAvailable = computed(
  () => !!model.value && imageModels.value.some((item) => item.model === model.value),
)
const chatModelAvailable = computed(
  () => !!chatModel.value && chatModels.value.some((item) => item.model === chatModel.value),
)
/** AI 消除 only offers models whose image.edit capabilities allow a mask. */
const eraseModels = computed(() =>
  imageModels.value.filter((item) => normalizeModelCapabilities(item.capabilities).supports_mask),
)
const eraseActiveModel = computed(() => eraseModels.value.find((item) => item.model === eraseModel.value) || null)
const eraseCapabilities = computed(() => normalizeModelCapabilities(eraseActiveModel.value?.capabilities))
const eraseSizeOptions = computed(() => eraseCapabilities.value.size_options)
const eraseSupportsMask = computed(() => !!eraseActiveModel.value && eraseCapabilities.value.supports_mask)
const eraseModelAvailable = computed(
  () => !!eraseModel.value && eraseModels.value.some((item) => item.model === eraseModel.value),
)
const eraseBillingHint = computed(() => {
  const item = eraseActiveModel.value
  if (!item) return '请选择支持蒙版的图片编辑模型（暂无可用模型时不会发起调用）。'
  if (priceIsFree(item)) return '当前消除模型免费，本次不产生模型费用。'
  const cents = effectivePriceCents(item)
  if (item.unit === 'image') return `本次约 ${formatMoney(cents)}（1 张 × ${formatMoney(cents)}，按当前单价；实际以调用账单为准）。`
  if (item.unit === 'token') return `按 token 用量计费（${priceText(item)}），提交前无法精确预估，实际以调用账单为准。`
  return `按 ${priceUnitShort(item.unit)} 计费（${priceText(item)}），实际以调用账单为准。`
})
function reloadModels(): void {
  void reloadImageModels()
  void reloadChatModels()
}
const sourceFile = ref<File | null>(null)
const sourceUrl = ref('')
const sourcePreview = ref('')
const sourceName = ref('')
const sourceObjectUrl = ref('')
const createdObjectUrls = new Set<string>()
const sourceStates = new Map<string, SourceState>()
const currentSourceId = ref('')
const sourceOriginId = ref('')
const sourceDims = ref<{ width: number; height: number } | null>(null)
const cropOpen = ref(false)
const transformOpen = ref(false)
const eraseOpen = ref(false)
const eraseEditor = ref<EraseSource | null>(null)
const eraseDraft = ref<EraseDraft | null>(null)
const eraseLoading = ref(false)
const eraseBusy = ref(false)
const erasePrompt = ref('')
const eraseModel = ref('')
const eraseQuality = ref('auto')
const eraseSize = ref('')
const eraseError = ref('')
let eraseLoadSeq = 0
const versions = ref<EditVersion[]>([])
const activeId = ref('')
const auth = useUserAuthStore()
const running = ref(false)
const error = ref('')
const annotations = ref<Annotation[]>([])
const annotationMode = ref(false)
const drawTool = ref<DrawTool>('pin')
const shapes = ref<DrawShape[]>([])
const draftShape = ref<DrawShape | null>(null)
const allShapes = computed(() => draftShape.value ? [...shapes.value, draftShape.value] : shapes.value)
const selectedShapeId = ref('')
const selectedShape = computed(() => shapes.value.find((shape) => shape.id === selectedShapeId.value) || null)
const selectedShapeBounds = computed<ShapeBounds | null>(() => selectedShape.value ? shapeBounds(selectedShape.value) : null)
const shapeTextLabels = computed(() =>
  shapes.value
    .filter((shape) => !!shape.text?.trim())
    .map((shape) => ({
      id: shape.id,
      text: (shape.text || '').trim().slice(0, 80),
      style: {
        left: `${shapeBounds(shape).left}%`,
        top: `${shapeBounds(shape).top}%`,
      },
    })),
)
const showShapeHandles = computed(
  () => !!selectedShape.value && !(annotationMode.value && drawTool.value === 'eraser'),
)
const selectionBoxStyle = computed(() => {
  const bounds = selectedShapeBounds.value
  if (!bounds) return {}
  return {
    left: `${bounds.left}%`,
    top: `${bounds.top}%`,
    width: `${Math.max(0, bounds.right - bounds.left)}%`,
    height: `${Math.max(0, bounds.bottom - bounds.top)}%`,
  }
})
const undoStack = ref<string[]>([])
const redoStack = ref<string[]>([])
const canUndo = computed(() => {
  const stack = undoStack.value
  if (!stack.length) return false
  if (stack.length > 1) return true
  return snapshotState() !== stack[stack.length - 1]
})
const canRedo = computed(() => redoStack.value.length > 0)
let historyTimer: number | null = null
let historyGuard = false
let shapeInteraction: ShapeInteraction | null = null
let eraserActive = false
let eraserLastPoint: Point | null = null
const latest = computed(() => versions.value.find((v) => v.id === activeId.value) || versions.value[0])
const uid = (): string => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`
const canRestoreSource = computed(
  () => !!sourceOriginId.value && !!currentSourceId.value && currentSourceId.value !== sourceOriginId.value,
)
const eraseBlock = computed(() => genboxEraseBlockReason({
  hasDraft: !!eraseDraft.value,
  sourceId: eraseDraft.value?.sourceId || '',
  currentSourceId: currentSourceId.value,
  prompt: erasePrompt.value,
  model: eraseModel.value,
  modelAvailable: eraseModelAvailable.value,
  supportsMask: eraseSupportsMask.value,
}))

function adoptSourceState(state: SourceState): void {
  sourceFile.value = state.file
  sourceUrl.value = state.url
  sourcePreview.value = state.preview
  sourceObjectUrl.value = state.objectUrl
  sourceName.value = state.name
  sourceDims.value = null
}

function setSourceOrigin(state: Omit<SourceState, 'id'>): string {
  // Callers (pickFile / useAsSource) reset the undo history right after, so
  // older source states can no longer be reached; drop their File references.
  // Object URLs stay in createdObjectUrls until unmount because versions may
  // still show them as their "改图前" image.
  sourceStates.clear()
  const id = uid()
  const created: SourceState = { id, ...state }
  sourceStates.set(id, created)
  currentSourceId.value = id
  sourceOriginId.value = id
  adoptSourceState(created)
  return id
}

function resetAnnotationState(): void {
  annotations.value = []
  shapes.value = []
  draftShape.value = null
  annotationMode.value = false
  selectedShapeId.value = ''
  shapeInteraction = null
  eraserActive = false
  eraserLastPoint = null
}

function shapeBounds(shape: DrawShape): ShapeBounds {
  if (shape.type === 'brush' && shape.points?.length) {
    const xs = shape.points.map((point) => Number(point[0]))
    const ys = shape.points.map((point) => Number(point[1]))
    return { left: Math.min(...xs), top: Math.min(...ys), right: Math.max(...xs), bottom: Math.max(...ys) }
  }
  return {
    left: Math.min(shape.x1, shape.x2),
    top: Math.min(shape.y1, shape.y2),
    right: Math.max(shape.x1, shape.x2),
    bottom: Math.max(shape.y1, shape.y2),
  }
}

function shapeToolLabel(shape: DrawShape): string {
  if (shape.type === 'rect') return '矩形'
  if (shape.type === 'ellipse') return '椭圆'
  if (shape.type === 'arrow') return '箭头'
  return '画笔'
}

function shapeTextPlaceholder(shape: DrawShape): string {
  return `给这个${shapeToolLabel(shape)}补一句修改说明（可选）`
}

function handleName(handle: ShapeHandle): string {
  return HANDLE_NAMES[handle]
}

function handleStyle(handle: ShapeHandle): Record<string, string> {
  const bounds = selectedShapeBounds.value
  if (!bounds) return {}
  const x = handle.includes('w') ? bounds.left : handle.includes('e') ? bounds.right : (bounds.left + bounds.right) / 2
  const y = handle.includes('n') ? bounds.top : handle.includes('s') ? bounds.bottom : (bounds.top + bounds.bottom) / 2
  return { left: `${x}%`, top: `${y}%` }
}

function cloneShape(shape: DrawShape): DrawShape {
  return {
    ...shape,
    ...(Array.isArray(shape.points) ? { points: shape.points.map((point) => [Number(point[0]), Number(point[1])]) } : {}),
  }
}

function selectShape(shapeId: string): void {
  if (shapes.value.some((shape) => shape.id === shapeId)) selectedShapeId.value = shapeId
}

function removeShape(shapeId: string): void {
  shapes.value = shapes.value.filter((shape) => shape.id !== shapeId)
  if (selectedShapeId.value === shapeId) selectedShapeId.value = ''
  if (shapeInteraction?.shapeId === shapeId) shapeInteraction = null
}

function snapshotState(): string {
  return JSON.stringify({
    prompt: prompt.value,
    annotations: annotations.value,
    shapes: shapes.value,
    versions: versions.value,
    activeId: activeId.value,
    sourceId: currentSourceId.value,
  })
}

function initHistory(): void {
  if (historyTimer !== null) {
    window.clearTimeout(historyTimer)
    historyTimer = null
  }
  undoStack.value = [snapshotState()]
  redoStack.value = []
}

function commitHistoryNow(): void {
  if (historyTimer !== null) {
    window.clearTimeout(historyTimer)
    historyTimer = null
  }
  if (historyGuard) return
  const snapshot = snapshotState()
  if (snapshot === undoStack.value[undoStack.value.length - 1]) return
  undoStack.value = [...undoStack.value, snapshot].slice(-50)
  redoStack.value = []
}

function scheduleHistory(): void {
  if (historyGuard) return
  if (historyTimer !== null) window.clearTimeout(historyTimer)
  if (snapshotState() !== undoStack.value[undoStack.value.length - 1]) redoStack.value = []
  historyTimer = window.setTimeout(() => {
    historyTimer = null
    const snapshot = snapshotState()
    if (snapshot === undoStack.value[undoStack.value.length - 1]) return
    undoStack.value = [...undoStack.value, snapshot].slice(-50)
    redoStack.value = []
  }, 350)
}

async function applyEditSnapshot(snapshot: string): Promise<void> {
  const data = JSON.parse(snapshot) as Partial<EditSnapshot>
  historyGuard = true
  try {
    prompt.value = typeof data.prompt === 'string' ? data.prompt : ''
    annotations.value = Array.isArray(data.annotations) ? data.annotations.map((item) => ({ ...item })) : []
    shapes.value = Array.isArray(data.shapes) ? data.shapes.map(cloneShape) : []
    versions.value = Array.isArray(data.versions) ? data.versions.map((version) => ({ ...version })) : []
    activeId.value = typeof data.activeId === 'string' ? data.activeId : ''
    const snapshotSource = typeof data.sourceId === 'string' ? sourceStates.get(data.sourceId) : undefined
    if (snapshotSource) {
      currentSourceId.value = snapshotSource.id
      adoptSourceState(snapshotSource)
    }
    draftShape.value = null
    shapeInteraction = null
    eraserActive = false
    eraserLastPoint = null
    if (selectedShapeId.value && !shapes.value.some((shape) => shape.id === selectedShapeId.value)) selectedShapeId.value = ''
    await nextTick()
  } finally {
    historyGuard = false
  }
}

async function undoHistory(): Promise<void> {
  if (!canUndo.value) return
  if (historyTimer !== null) {
    window.clearTimeout(historyTimer)
    historyTimer = null
  }
  const current = snapshotState()
  const stack = [...undoStack.value]
  if (current !== stack[stack.length - 1]) stack.push(current)
  if (stack.length < 2) return
  const previous = stack[stack.length - 2]
  undoStack.value = stack.slice(0, -1)
  redoStack.value = [...redoStack.value, current]
  await applyEditSnapshot(previous)
}

async function redoHistory(): Promise<void> {
  if (!canRedo.value) return
  if (historyTimer !== null) {
    window.clearTimeout(historyTimer)
    historyTimer = null
  }
  const next = redoStack.value[redoStack.value.length - 1]
  redoStack.value = redoStack.value.slice(0, -1)
  undoStack.value = [...undoStack.value, next]
  await applyEditSnapshot(next)
}

function handleHistoryKeydown(event: KeyboardEvent): void {
  if (event.defaultPrevented || event.isComposing) return
  if (cropOpen.value || transformOpen.value || eraseOpen.value) return
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return
  const key = event.key.toLowerCase()
  const isUndo = key === 'z' && !event.shiftKey
  const isRedo = (key === 'z' && event.shiftKey) || (key === 'y' && !event.shiftKey)
  if (!isUndo && !isRedo) return
  event.preventDefault()
  if (isUndo) void undoHistory()
  else void redoHistory()
}

function applySourceFile(file: File): void {
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '图片不能超过 50MB'; return }
  const objectUrl = URL.createObjectURL(file)
  createdObjectUrls.add(objectUrl)
  setSourceOrigin({ file, url: '', preview: objectUrl, objectUrl, name: file.name })
  resetAnnotationState()
  initHistory()
  error.value = ''
}
function pickFile(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  applySourceFile(file)
}

const { dragging: dropDragging } = useImageFileDrop({
  enabled: () => !running.value
    && !eraseBusy.value
    && !eraseLoading.value
    && !eraseOpen.value
    && !cropOpen.value
    && !transformOpen.value,
  onFiles: (files) => {
    const file = files[0]
    if (file) applySourceFile(file)
  },
  onRejected: (result) => {
    error.value = describeImageDropResult(result)
  },
  onBusy: () => {
    error.value = '正在处理当前底图，请稍后再拖入新的底图'
  },
  onError: () => {
    error.value = '载入底图失败，请重试'
  },
})
function useAsSource(url: string, name = '来自上一个改图结果', focusPrompt = true): void {
  setSourceOrigin({ file: null, url, preview: url, objectUrl: '', name })
  prompt.value = ''
  resetAnnotationState()
  initHistory()
  if (focusPrompt) {
    document.getElementById('genbox-edit-prompt')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    document.getElementById('genbox-edit-prompt')?.focus()
  }
}
function onSourceImageLoad(event: Event): void {
  const img = event.target as HTMLImageElement
  if (img.naturalWidth > 0 && img.naturalHeight > 0) sourceDims.value = { width: img.naturalWidth, height: img.naturalHeight }
}
function openCropDialog(): void {
  if (!sourcePreview.value || running.value || cropOpen.value || transformOpen.value) return
  cropOpen.value = true
}
function openTransformDialog(): void {
  if (!sourcePreview.value || running.value || cropOpen.value || transformOpen.value) return
  transformOpen.value = true
}
function closeCropDialog(): void { cropOpen.value = false }
function closeTransformDialog(): void { transformOpen.value = false }
function confirmClearMarks(message: string): boolean {
  if (!annotations.value.length && !shapes.value.length) return true
  return window.confirm(message)
}
function applyLocalImageResult(result: LocalImageEditResult): void {
  commitHistoryNow()
  const objectUrl = URL.createObjectURL(result.file)
  createdObjectUrls.add(objectUrl)
  const id = uid()
  const state: SourceState = {
    id,
    file: result.file,
    url: '',
    preview: objectUrl,
    objectUrl,
    name: `${result.action} · ${result.width} × ${result.height} px`,
  }
  sourceStates.set(id, state)
  currentSourceId.value = id
  adoptSourceState(state)
  resetAnnotationState()
  error.value = ''
  toastSuccess(`已应用${result.action}：${result.width} × ${result.height} px（不扣费，可撤销）`)
}
function applyCropResult(result: LocalImageEditResult): void {
  if (!cropOpen.value || running.value) return
  if (!confirmClearMarks('应用裁剪后会清除当前批注与图形，是否继续？')) return
  applyLocalImageResult(result)
  cropOpen.value = false
}
function applyTransformResult(result: LocalImageEditResult): void {
  if (!transformOpen.value || running.value) return
  if (!confirmClearMarks('应用旋转 / 翻转后会清除当前批注与图形，是否继续？')) return
  applyLocalImageResult(result)
  transformOpen.value = false
}
function restoreSourceOrigin(): void {
  if (running.value || !canRestoreSource.value) return
  const origin = sourceStates.get(sourceOriginId.value)
  if (!origin) return
  if (!confirmClearMarks('恢复原图会清除当前批注与图形，是否继续？')) return
  commitHistoryNow()
  currentSourceId.value = origin.id
  adoptSourceState(origin)
  resetAnnotationState()
  error.value = ''
  toastSuccess('已恢复原图（可用撤销恢复刚才的编辑）')
}
function addAnnotation(event: MouseEvent): void {
  if (!annotationMode.value || drawTool.value !== 'pin') return
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  annotations.value.push({
    id: uid(),
    x: Math.round(Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100)) * 10) / 10,
    y: Math.round(Math.min(100, Math.max(0, ((event.clientY - rect.top) / rect.height) * 100)) * 10) / 10,
    text: '',
  })
  selectedShapeId.value = ''
  event.stopPropagation()
}
function removeAnnotation(annotationId: string): void {
  annotations.value = annotations.value.filter((item) => item.id !== annotationId)
}
function toggleAnnotation(): void {
  annotationMode.value = !annotationMode.value
  if (annotationMode.value) drawTool.value = 'pin'
  draftShape.value = null
}
function clearMarks(): void {
  annotations.value = []
  shapes.value = []
  draftShape.value = null
  selectedShapeId.value = ''
  shapeInteraction = null
  eraserActive = false
  eraserLastPoint = null
}
function normalizedPoint(event: PointerEvent | MouseEvent): { x: number; y: number } | null {
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return null
  const rect = img.getBoundingClientRect()
  if (!rect.width || !rect.height) return null
  return {
    x: Math.round(Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100)) * 10) / 10,
    y: Math.round(Math.min(100, Math.max(0, ((event.clientY - rect.top) / rect.height) * 100)) * 10) / 10,
  }
}
function clampValue(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}
function round2(value: number): number {
  return Math.round(value * 100) / 100
}
function shapeHitByPoint(shape: DrawShape, point: Point, tolerance = 3): boolean {
  const bounds = shapeBounds(shape)
  return point.x >= bounds.left - tolerance && point.x <= bounds.right + tolerance
    && point.y >= bounds.top - tolerance && point.y <= bounds.bottom + tolerance
}
function eraseShapesAt(point: Point): void {
  if (!shapes.value.length) return
  const nextShapes = shapes.value.filter((shape) => !shapeHitByPoint(shape, point))
  if (nextShapes.length === shapes.value.length) return
  shapes.value = nextShapes
  if (selectedShapeId.value && !nextShapes.some((shape) => shape.id === selectedShapeId.value)) selectedShapeId.value = ''
}
function startEraser(event: PointerEvent, point: Point): void {
  commitHistoryNow()
  eraserActive = true
  eraserLastPoint = point
  eraseShapesAt(point)
  try { (event.currentTarget as Element | null)?.setPointerCapture?.(event.pointerId) } catch { /* synthetic pointer */ }
}
function continueEraser(point: Point): void {
  if (!eraserActive) return
  const last = eraserLastPoint || point
  const distance = Math.hypot(point.x - last.x, point.y - last.y)
  const steps = Math.max(1, Math.ceil(distance / 1.5))
  for (let index = 1; index <= steps; index += 1) {
    eraseShapesAt({
      x: last.x + ((point.x - last.x) * index) / steps,
      y: last.y + ((point.y - last.y) * index) / steps,
    })
  }
  eraserLastPoint = point
}
function onShapePointerDown(shape: DrawShape, event: PointerEvent): void {
  if (event.button !== 0) return
  const point = normalizedPoint(event)
  if (!point) return
  if (annotationMode.value && drawTool.value === 'eraser') {
    startShape(event)
    return
  }
  event.preventDefault()
  selectShape(shape.id)
  commitHistoryNow()
  shapeInteraction = {
    kind: 'move',
    shapeId: shape.id,
    startPoint: point,
    startShape: cloneShape(shape),
    bounds: shapeBounds(shape),
    captureEl: event.currentTarget as Element | null,
  }
  try { (event.currentTarget as Element | null)?.setPointerCapture?.(event.pointerId) } catch { /* synthetic pointer */ }
}
function startResize(handle: ShapeHandle, event: PointerEvent): void {
  if (event.button !== 0) return
  const shape = selectedShape.value
  const point = normalizedPoint(event)
  if (!shape || !point) return
  event.preventDefault()
  commitHistoryNow()
  shapeInteraction = {
    kind: 'resize',
    shapeId: shape.id,
    handle,
    startPoint: point,
    startShape: cloneShape(shape),
    bounds: shapeBounds(shape),
    captureEl: event.currentTarget as Element | null,
  }
  try { (event.currentTarget as Element | null)?.setPointerCapture?.(event.pointerId) } catch { /* synthetic pointer */ }
}
function updateShapeInteraction(event: PointerEvent): void {
  const interaction = shapeInteraction
  if (!interaction) return
  const point = normalizedPoint(event)
  if (!point) return
  const shape = shapes.value.find((item) => item.id === interaction.shapeId)
  if (!shape) {
    shapeInteraction = null
    return
  }
  event.preventDefault()
  const startShape = interaction.startShape
  if (interaction.kind === 'move') {
    const dx = clampValue(point.x - interaction.startPoint.x, -interaction.bounds.left, 100 - interaction.bounds.right)
    const dy = clampValue(point.y - interaction.startPoint.y, -interaction.bounds.top, 100 - interaction.bounds.bottom)
    if (startShape.points?.length) {
      shape.points = startShape.points.map(([px, py]) => [round2(px + dx), round2(py + dy)])
    }
    shape.x1 = round2(startShape.x1 + dx)
    shape.y1 = round2(startShape.y1 + dy)
    shape.x2 = round2(startShape.x2 + dx)
    shape.y2 = round2(startShape.y2 + dy)
    return
  }
  const handle = interaction.handle
  const bounds = interaction.bounds
  const dx = point.x - interaction.startPoint.x
  const dy = point.y - interaction.startPoint.y
  const minSize = 0.8
  let left = bounds.left
  let right = bounds.right
  let top = bounds.top
  let bottom = bounds.bottom
  if (handle.includes('w')) left = clampValue(bounds.left + dx, 0, Math.max(0, right - minSize))
  if (handle.includes('e')) right = clampValue(bounds.right + dx, Math.min(100, left + minSize), 100)
  if (handle.includes('n')) top = clampValue(bounds.top + dy, 0, Math.max(0, bottom - minSize))
  if (handle.includes('s')) bottom = clampValue(bounds.bottom + dy, Math.min(100, top + minSize), 100)
  if (startShape.type === 'brush' && startShape.points?.length) {
    const width = bounds.right - bounds.left
    const height = bounds.bottom - bounds.top
    shape.points = startShape.points.map(([px, py]) => [
      round2(left + (width > 0.0001 ? ((px - bounds.left) / width) * (right - left) : (right - left) / 2)),
      round2(top + (height > 0.0001 ? ((py - bounds.top) / height) * (bottom - top) : (bottom - top) / 2)),
    ])
    shape.x1 = round2(left)
    shape.x2 = round2(right)
    shape.y1 = round2(top)
    shape.y2 = round2(bottom)
    return
  }
  if (startShape.x2 >= startShape.x1) {
    shape.x1 = round2(left)
    shape.x2 = round2(right)
  } else {
    shape.x1 = round2(right)
    shape.x2 = round2(left)
  }
  if (startShape.y2 >= startShape.y1) {
    shape.y1 = round2(top)
    shape.y2 = round2(bottom)
  } else {
    shape.y1 = round2(bottom)
    shape.y2 = round2(top)
  }
}
function endShapeInteraction(event: PointerEvent): void {
  if (!shapeInteraction) return
  const captureEl = shapeInteraction.captureEl
  shapeInteraction = null
  try { captureEl?.releasePointerCapture?.(event.pointerId) } catch { /* synthetic pointer */ }
}
function startShape(event: PointerEvent): void {
  if (!annotationMode.value || event.button !== 0) return
  const tool = drawTool.value
  if (tool === 'pin') return
  const point = normalizedPoint(event)
  if (!point) return
  event.preventDefault()
  if (tool === 'eraser') {
    startEraser(event, point)
    return
  }
  selectedShapeId.value = ''
  draftShape.value = {
    id: uid(), type: tool, x1: point.x, y1: point.y, x2: point.x, y2: point.y,
    ...(tool === 'brush' ? { points: [[point.x, point.y]] } : {}),
  }
  try { (event.currentTarget as HTMLElement).setPointerCapture?.(event.pointerId) } catch { /* synthetic pointer or unsupported */ }
}
function moveShape(event: PointerEvent): void {
  if (shapeInteraction) {
    updateShapeInteraction(event)
    return
  }
  if (eraserActive) {
    const eraserPoint = normalizedPoint(event)
    if (eraserPoint) continueEraser(eraserPoint)
    return
  }
  const shape = draftShape.value
  if (!shape) return
  const point = normalizedPoint(event)
  if (!point) return
  if (shape.type === 'brush') {
    const points = shape.points || (shape.points = [])
    const last = points[points.length - 1]
    if (!last || Math.hypot(point.x - last[0], point.y - last[1]) > 0.45) points.push([point.x, point.y])
  } else {
    shape.x2 = point.x
    shape.y2 = point.y
  }
}
function endShape(event: PointerEvent): void {
  if (shapeInteraction) {
    endShapeInteraction(event)
    return
  }
  if (eraserActive) {
    eraserActive = false
    eraserLastPoint = null
    try { (event.currentTarget as Element | null)?.releasePointerCapture?.(event.pointerId) } catch { /* noop */ }
    return
  }
  const shape = draftShape.value
  if (!shape) return
  let added = false
  if (shape.type === 'brush') {
    if ((shape.points || []).length > 1) {
      shapes.value.push(shape)
      added = true
    }
  } else if (Math.hypot(shape.x2 - shape.x1, shape.y2 - shape.y1) > 1.2) {
    shapes.value.push(shape)
    added = true
  }
  draftShape.value = null
  if (added) selectedShapeId.value = shape.id
  try { (event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId) } catch { /* noop */ }
}
async function annotatedFile(): Promise<File | null> {
  const img = document.querySelector('.up-genboxedit__drop img') as HTMLImageElement | null
  if (!img || !img.naturalWidth) return null
  const scale = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(img.naturalWidth * scale))
  canvas.height = Math.max(1, Math.round(img.naturalHeight * scale))
  const ctx = canvas.getContext('2d')
  if (!ctx) return null
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
  const r = Math.max(11, Math.floor(Math.min(canvas.width, canvas.height) * 0.022))
  ctx.textAlign = 'center'
  ctx.textBaseline = 'middle'
  annotations.value.forEach((annotation, index) => {
    const x = (annotation.x / 100) * canvas.width
    const y = (annotation.y / 100) * canvas.height
    ctx.beginPath()
    ctx.arc(x, y, r, 0, Math.PI * 2)
    ctx.fillStyle = '#e11d48'
    ctx.fill()
    ctx.strokeStyle = '#ffffff'
    ctx.lineWidth = Math.max(2, r * 0.16)
    ctx.stroke()
    ctx.fillStyle = '#ffffff'
    ctx.font = `bold ${Math.round(r * 1.2)}px sans-serif`
    ctx.fillText(String(index + 1), x, y + 1)
  })
  const line = Math.max(4, Math.round(Math.min(canvas.width, canvas.height) * 0.007))
  ctx.save()
  ctx.strokeStyle = '#e11d48'
  ctx.fillStyle = '#e11d48'
  ctx.lineWidth = line
  ctx.lineJoin = 'round'
  ctx.lineCap = 'round'
  for (const shape of shapes.value) {
    const x1 = (shape.x1 / 100) * canvas.width
    const y1 = (shape.y1 / 100) * canvas.height
    const x2 = (shape.x2 / 100) * canvas.width
    const y2 = (shape.y2 / 100) * canvas.height
    if (shape.type === 'rect') {
      if (Math.abs(x2 - x1) < 2 || Math.abs(y2 - y1) < 2) continue
      ctx.strokeRect(Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1))
    } else if (shape.type === 'ellipse') {
      ctx.beginPath()
      ctx.ellipse((x1 + x2) / 2, (y1 + y2) / 2, Math.abs(x2 - x1) / 2, Math.abs(y2 - y1) / 2, 0, 0, Math.PI * 2)
      ctx.stroke()
    } else if (shape.type === 'arrow') {
      const angle = Math.atan2(y2 - y1, x2 - x1)
      const head = Math.max(line * 3, 14)
      ctx.beginPath()
      ctx.moveTo(x1, y1)
      ctx.lineTo(x2, y2)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(x2, y2)
      ctx.lineTo(x2 - head * Math.cos(angle - 0.45), y2 - head * Math.sin(angle - 0.45))
      ctx.lineTo(x2 - head * Math.cos(angle + 0.45), y2 - head * Math.sin(angle + 0.45))
      ctx.closePath()
      ctx.fill()
    } else if ((shape.points || []).length > 1) {
      ctx.beginPath()
      ;(shape.points || []).forEach((point, index) => {
        const px = (point[0] / 100) * canvas.width
        const py = (point[1] / 100) * canvas.height
        if (index === 0) ctx.moveTo(px, py)
        else ctx.lineTo(px, py)
      })
      ctx.stroke()
    }
  }
  ctx.restore()
  ctx.save()
  for (const shape of shapes.value) {
    const label = (shape.text || '').trim()
    if (!label) continue
    const bounds = shapeBounds(shape)
    const fontSize = Math.max(13, Math.round(Math.min(canvas.width, canvas.height) * 0.028))
    const pad = Math.max(4, Math.round(fontSize * 0.3))
    ctx.font = `600 ${fontSize}px sans-serif`
    ctx.textAlign = 'left'
    ctx.textBaseline = 'top'
    const maxTextWidth = Math.max(30, canvas.width - pad * 2 - 8)
    let shown = label.replace(/\s+/g, ' ')
    if (ctx.measureText(shown).width > maxTextWidth) {
      while (shown.length > 1 && ctx.measureText(`${shown}…`).width > maxTextWidth) shown = shown.slice(0, -1)
      shown = `${shown}…`
    }
    const boxWidth = Math.min(canvas.width, Math.ceil(ctx.measureText(shown).width) + pad * 2)
    const boxHeight = fontSize + pad * 2
    const boxX = clampValue((bounds.left / 100) * canvas.width, 0, Math.max(0, canvas.width - boxWidth))
    let boxY = (bounds.top / 100) * canvas.height - boxHeight - Math.max(2, line * 0.5)
    if (boxY < 0) boxY = Math.min(canvas.height - boxHeight, (bounds.top / 100) * canvas.height + Math.max(2, line * 0.5))
    boxY = clampValue(boxY, 0, Math.max(0, canvas.height - boxHeight))
    ctx.fillStyle = 'rgba(225, 29, 72, 0.94)'
    ctx.fillRect(boxX, boxY, boxWidth, boxHeight)
    ctx.fillStyle = '#ffffff'
    ctx.fillText(shown, boxX + pad, boxY + pad)
  }
  ctx.restore()
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
  return blob ? new File([blob], 'genbox-annotated.png', { type: 'image/png' }) : null
}
function normalizedSource(): string {
  const url = sourcePreview.value || sourceUrl.value
  try { return new URL(url, window.location.origin).href } catch { return url }
}
async function generate(): Promise<void> {
  if (running.value || eraseLoading.value) return
  const text = prompt.value.trim()
  if (!text) { error.value = '请输入修改要求'; return }
  if (!modelAvailable.value) { error.value = imageModelsEmptyMessage.value || '当前没有可用图像模型'; return }
  if (!sourceFile.value && !sourceUrl.value) { error.value = '请先选择底图'; return }
  const before = sourceFile.value ? (sourceObjectUrl.value || normalizedSource()) : normalizedSource()
  running.value = true
  error.value = ''
  try {
    const numberedNotes = annotations.value.map((item, index) => `${index + 1}. ${item.text.trim() || '按该位置调整画面'}`).join('\n')
    const shapeNotes = shapes.value.map((shape, index) => `${index + 1}. ${shapeToolLabel(shape)}：${(shape.text || '').trim() || '按红色图形标出的区域修改'}`).join('\n')
    const shapeNote = shapeNotes ? `图中红色图形标出的修改区域（含图形文字）：\n${shapeNotes}` : ''
    const annotationNotes = annotations.value.length || shapes.value.length
      ? '\n\n请优先按图片中红色标注修改：\n' + [numberedNotes, shapeNote].filter(Boolean).join('\n')
      : ''
    const finalPrompt = text + annotationNotes
    let result
    let sendFile = sourceFile.value
    if (annotations.value.length || shapes.value.length) sendFile = await annotatedFile()
    if (sendFile) {
      const form = new FormData()
      form.append('prompt', finalPrompt)
      form.append('model', model.value)
      form.append('n', '1')
      form.append('quality', quality.value)
      form.append('response_format', 'url')
      form.append('images', sendFile, sendFile.name)
      result = await workshopApi.edit(form)
    } else {
      result = await workshopApi.editByUrl({ prompt: finalPrompt, model: model.value, n: 1, size: null, quality: quality.value, image_url: normalizedSource() })
    }
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    commitHistoryNow()
    const version: EditVersion = { id: uid(), before, after: images[0], prompt: text, model: model.value, at: Date.now() }
    versions.value = [version, ...versions.value].slice(0, MAX_STORED_EDIT_VERSIONS)
    activeId.value = version.id
    resetAnnotationState()
    toastSuccess('已生成新版本')
  } catch (err) {
    error.value = errorMessage(err, '改图失败，请稍后重试')
  } finally {
    running.value = false
  }
}

// ------------------------------------------------------------ AI 消除 (mask)

function clearEraseDraft(): void {
  const draft = eraseDraft.value
  if (draft?.maskPreview) {
    URL.revokeObjectURL(draft.maskPreview)
    createdObjectUrls.delete(draft.maskPreview)
  }
  eraseDraft.value = null
  erasePrompt.value = ''
  eraseError.value = ''
  eraseOpen.value = false
  eraseEditor.value = null
}

function clearEraseState(): void {
  eraseLoadSeq += 1
  eraseLoading.value = false
  clearEraseDraft()
}

function closeEraseEditor(): void {
  // Cancelling the dialog keeps an already-applied mask (KlongMaskEditor's contract).
  eraseOpen.value = false
  eraseEditor.value = null
}

async function openEraseEditor(prefetched?: File): Promise<void> {
  if (running.value || eraseLoading.value) return
  if (!sourcePreview.value) { eraseError.value = '请先选择底图，再使用 AI 消除'; return }
  eraseError.value = ''
  const draft = eraseDraft.value
  if (draft) {
    if (draft.sourceId !== currentSourceId.value) { clearEraseDraft(); return }
    eraseEditor.value = {
      sourceId: draft.sourceId,
      sourceFile: draft.sourceFile,
      sourcePreview: draft.sourcePreview,
      sourceUrl: draft.sourceUrl,
      before: draft.before,
    }
    eraseOpen.value = true
    return
  }
  const seq = ++eraseLoadSeq
  const sourceId = currentSourceId.value
  const preview = sourcePreview.value
  const normalized = normalizedSource()
  const before = sourceFile.value ? (sourceObjectUrl.value || normalized) : normalized
  eraseLoading.value = true
  try {
    // eraseFromVersion already read + validated this File; reuse it instead of
    // fetching the same version image a second time.
    let file = prefetched || sourceFile.value
    if (!file) {
      // The mask editor must paint on real bytes. Only the local File or a
      // same-origin URL may be fetched; external links are never proxied here.
      file = await genboxEraseLoadSourceFile(sourceUrl.value, window.location.origin)
    }
    if (seq !== eraseLoadSeq) return
    if (currentSourceId.value !== sourceId || sourcePreview.value !== preview) return
    eraseEditor.value = { sourceId, sourceFile: file, sourcePreview: preview, sourceUrl: normalized, before }
    eraseOpen.value = true
  } catch (err) {
    if (seq === eraseLoadSeq) eraseError.value = errorMessage(err, 'AI 消除底图读取失败，请重试')
  } finally {
    if (seq === eraseLoadSeq) eraseLoading.value = false
  }
}

function applyEraseMask(file: File): void {
  const editor = eraseEditor.value
  if (!editor || editor.sourceId !== currentSourceId.value) {
    eraseOpen.value = false
    eraseEditor.value = null
    toastError('底图已变化，请重新点「AI 消除」涂抹蒙版')
    return
  }
  const mask = new File([file], 'genbox-erase-mask.png', { type: 'image/png' })
  const previousPreview = eraseDraft.value?.maskPreview
  if (previousPreview) {
    URL.revokeObjectURL(previousPreview)
    createdObjectUrls.delete(previousPreview)
  }
  const maskPreview = URL.createObjectURL(mask)
  createdObjectUrls.add(maskPreview)
  eraseDraft.value = {
    sourceId: editor.sourceId,
    sourceFile: editor.sourceFile,
    sourcePreview: editor.sourcePreview,
    sourceUrl: editor.sourceUrl,
    before: editor.before,
    mask,
    maskPreview,
  }
  if (!erasePrompt.value.trim()) erasePrompt.value = GENBOX_ERASE_DEFAULT_PROMPT
  eraseOpen.value = false
  eraseEditor.value = null
  eraseError.value = ''
  // Applying a mask only readies the confirm panel: no edit request happens here.
  toastSuccess('蒙版已就绪：确认消除要求与模型后，点「开始消除」才会调用模型并计费')
  void nextTick(() => { document.getElementById('genbox-erase-prompt')?.focus() })
}

async function startErase(): Promise<void> {
  if (running.value || eraseBusy.value || eraseLoading.value) return
  const draft = eraseDraft.value
  if (!draft) return
  const block = eraseBlock.value
  if (block) { eraseError.value = block; return }
  if (draft.sourceId !== currentSourceId.value) { eraseError.value = '底图已变化，请重新点「AI 消除」涂抹并应用蒙版'; return }
  // Freeze everything the paid request reads: the new version must record
  // exactly what was sent even if the form changes while it is in flight.
  const text = erasePrompt.value.trim()
  const requestModel = eraseModel.value
  const requestSize = eraseSize.value
  const requestQuality = eraseQuality.value
  eraseError.value = ''
  running.value = true
  eraseBusy.value = true
  try {
    const form = genboxEraseForm({
      prompt: text,
      model: requestModel,
      quality: requestQuality,
      size: requestSize,
      image: draft.sourceFile,
      imageName: draft.sourceFile.name || 'genbox-erase-source.png',
      mask: draft.mask,
      maskName: draft.mask.name || 'genbox-erase-mask.png',
    })
    const result = await workshopApi.edit(form)
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    commitHistoryNow()
    const version: EditVersion = { id: uid(), before: draft.before, after: images[0], prompt: text, model: requestModel, at: Date.now() }
    versions.value = [version, ...versions.value].slice(0, MAX_STORED_EDIT_VERSIONS)
    activeId.value = version.id
    if (eraseDraft.value === draft) clearEraseDraft()
    if (currentSourceId.value === draft.sourceId) resetAnnotationState()
    toastSuccess('已生成新的 AI 消除版本')
  } catch (err) {
    // No automatic retry: keep the applied mask + prompt so the user can press 开始消除 again.
    eraseError.value = errorMessage(err, 'AI 消除失败，请稍后重试（失败不扣费，可保留蒙版再试）')
  } finally {
    running.value = false
    eraseBusy.value = false
  }
}

async function eraseFromVersion(url: string): Promise<void> {
  if (running.value || eraseLoading.value || !url) return
  // Read + validate the version image FIRST. `useAsSource` (which clears the
  // prompt, annotations, undo stack and other source states) only runs inside
  // `commit`, i.e. after the fetch succeeded; a 404 / non-image / oversized
  // response leaves the current source and form exactly as they were.
  const seq = ++eraseLoadSeq
  eraseError.value = ''
  await genboxEraseSwitchVersionSource(url, window.location.origin, {
    isCurrent: () => seq === eraseLoadSeq,
    canCommit: () => !running.value,
    setLoading: (loading) => { if (seq === eraseLoadSeq) eraseLoading.value = loading },
    setError: (message) => { if (seq === eraseLoadSeq) eraseError.value = message },
    commit: async (file) => {
      useAsSource(url, '来自上一个改图结果', false)
      await nextTick()
      // Hand the already-fetched File to the editor so it does not refetch.
      await openEraseEditor(file)
    },
  })
}

function saveLatest(): void {
  const version = latest.value
  if (!version || !version.after) return
  const result = addGenBoxLibrary({ url: version.after, prompt: version.prompt, model: version.model, source: 'edit' })
  toastSuccess(result === 'added' ? '已存入 图像工坊 · 媒体库' : '这张图已在媒体库中')
}

function restoreVersions(): void {
  const stored = readStoredHistoryArray(GENBOX_EDIT_VERSIONS_KEY, auth.user?.id)
  const restored: EditVersion[] = []
  const seen = new Set<string>()
  for (const entry of stored) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) continue
    const row = entry as Record<string, unknown>
    if (typeof row.id !== 'string' || !row.id || seen.has(row.id)) continue
    const before = persistableImageUrl(row.before)
    const after = persistableImageUrl(row.after)
    if (!before && !after) continue
    seen.add(row.id)
    const at = Number(row.at)
    restored.push({
      id: row.id,
      before,
      after,
      prompt: typeof row.prompt === 'string' ? row.prompt : '',
      model: typeof row.model === 'string' ? row.model : '',
      at: Number.isFinite(at) ? at : 0,
    })
    if (restored.length >= MAX_STORED_EDIT_VERSIONS) break
  }
  versions.value = restored
  const storedActive = readCreativeItem(GENBOX_EDIT_ACTIVE_KEY, auth.user?.id) || ''
  activeId.value = restored.some((version) => version.id === storedActive) ? storedActive : (restored[0]?.id || '')
}

function persistVersions(): void {
  const payload = versions.value.slice(0, MAX_STORED_EDIT_VERSIONS).map((version) => ({
    id: version.id,
    before: persistableImageUrl(version.before),
    after: persistableImageUrl(version.after),
    prompt: version.prompt,
    model: version.model,
    at: version.at,
  }))
  writeStoredHistoryArray(GENBOX_EDIT_VERSIONS_KEY, payload, auth.user?.id)
  writeCreativeItem(GENBOX_EDIT_ACTIVE_KEY, activeId.value || '', auth.user?.id)
}

function clearVersions(): void {
  if (running.value || !versions.value.length) return
  if (!window.confirm('清空全部改图历史吗？仅清除本机当前账号的改图记录，不影响媒体库。')) return
  commitHistoryNow()
  versions.value = []
  activeId.value = ''
  persistVersions()
  toastSuccess('已清空改图历史')
}

function selectVersion(versionId: string): void {
  if (activeId.value === versionId) return
  commitHistoryNow()
  activeId.value = versionId
}

async function enhancePrompt(): Promise<void> {
  const text = prompt.value.trim()
  if (!text || assistBusy.value) return
  if (!chatModelAvailable.value) {
    error.value = chatModelsEmptyMessage.value || '当前没有可用文本模型'
    return
  }
  if (text.length > 4000) { error.value = '修改要求超过 4000 字符，请缩短后再让助手优化'; return }
  assistBusy.value = true
  error.value = ''
  try {
    const result = await workshopApi.assistant({ message: `请把这段图片修改要求改写得更清楚、更适合图像编辑模型；保留原意和要保留/要修改的部分：\n${text}`, model: chatModel.value, history: [] })
    if (result.prompt) { prompt.value = result.prompt.slice(0, 50000); toastSuccess('已优化修改要求') }
    else error.value = result.reply || '助手这次没有返回可用修改要求'
  } catch (err) { error.value = errorMessage(err, '修改要求优化失败，请稍后重试') }
  finally { assistBusy.value = false }
}

restoreVersions()
watch([versions, activeId], persistVersions, { deep: true, immediate: true })
watch([prompt, annotations, shapes, versions, activeId, currentSourceId], scheduleHistory, { deep: true })
watch(eraseModels, (list) => {
  if (!list.length) return
  if (list.some((item) => item.model === eraseModel.value)) return
  eraseModel.value = (list.find((item) => item.model === model.value) || list[0]).model
}, { immediate: true })
watch(eraseSizeOptions, (options) => {
  if (options.some((option) => option.value === eraseSize.value)) return
  eraseSize.value = options.find((option) => option.value === '')?.value ?? options[0]?.value ?? ''
}, { immediate: true })
watch(currentSourceId, () => {
  if (eraseDraft.value || eraseOpen.value || eraseEditor.value || eraseLoading.value) clearEraseState()
  else eraseError.value = ''
})
watch(activeId, () => { clearEraseState() })
onMounted(() => {
  initHistory()
  window.addEventListener('keydown', handleHistoryKeydown)
  const from = String(route.query.from || '').trim()
  if (from) {
    useAsSource(from, '来自 图像工坊 · 媒体库')
  }
})
onBeforeUnmount(() => {
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  window.removeEventListener('keydown', handleHistoryKeydown)
  clearEraseState()
  for (const url of createdObjectUrls) URL.revokeObjectURL(url)
  createdObjectUrls.clear()
  sourceStates.clear()
})
</script>

<style scoped>
.up-genboxedit__grid { display: grid; grid-template-columns: minmax(0, .85fr) minmax(0, 1.15fr); gap: 14px; align-items: start; }
.up-genboxedit__form, .up-genboxedit__versions { padding: 17px; display: flex; flex-direction: column; gap: 9px; }
.up-genboxedit__historybar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
.up-genboxedit__historyactions { display: flex; gap: 6px; flex: none; }
.up-genboxedit__drop { min-height: 200px; border-radius: 10px; border: 1px dashed hsl(var(--border)); background: hsl(var(--muted) / .35); display: flex; align-items: center; justify-content: center; overflow: hidden; }
.up-genboxedit__stage { position: relative; display: inline-block; max-width: 100%; line-height: 0; }
.up-genboxedit__drop.is-annotating .up-genboxedit__stage { cursor: crosshair; }
.up-genboxedit__stage.is-drawing { touch-action: none; }
.up-genboxedit__stage.is-annotating { touch-action: none; }
.up-genboxedit__drop.is-annotating .up-genboxedit__stage.is-erasing { cursor: cell; }
.up-genboxedit__shapes { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; overflow: visible; }
.up-genboxedit__shapes :where(rect, ellipse, line, polyline) { fill: none; stroke: #e11d48; stroke-width: 2.5; vector-effect: non-scaling-stroke; }
.up-genboxedit__shapehit { pointer-events: visibleStroke; cursor: move; }
.up-genboxedit__shapehit > * { pointer-events: visibleStroke; }
.up-genboxedit__shapehit.is-passthrough, .up-genboxedit__shapehit.is-passthrough > * { pointer-events: none; cursor: crosshair; }
.up-genboxedit__shapelabels { position: absolute; inset: 0; overflow: visible; pointer-events: none; }
.up-genboxedit__shapelabel { position: absolute; display: block; max-width: 72%; overflow: hidden; padding: 1px 5px; border-radius: 4px; background: #e11d48; color: #fff; font-size: 10px; line-height: 1.5; text-overflow: ellipsis; white-space: nowrap; box-shadow: 0 1px 4px rgb(0 0 0 / .2); transform: translateY(calc(-100% - 4px)); }
.up-genboxedit__handles { position: absolute; inset: 0; pointer-events: none; }
.up-genboxedit__selectionbox { position: absolute; border: 1px dashed #e11d48; pointer-events: none; box-shadow: 0 0 0 1px rgb(255 255 255 / .8); }
.up-genboxedit__handle { position: absolute; width: 13px; height: 13px; margin: -6.5px 0 0 -6.5px; padding: 0; border: 2px solid #e11d48; border-radius: 3px; background: #fff; pointer-events: auto; touch-action: none; }
.up-genboxedit__handle.is-nw, .up-genboxedit__handle.is-se { cursor: nwse-resize; }
.up-genboxedit__handle.is-ne, .up-genboxedit__handle.is-sw { cursor: nesw-resize; }
.up-genboxedit__handle.is-n, .up-genboxedit__handle.is-s { cursor: ns-resize; }
.up-genboxedit__handle.is-e, .up-genboxedit__handle.is-w { cursor: ew-resize; }
.up-genboxedit__handle:focus-visible { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-genboxedit__shapelist { display: flex; flex-direction: column; gap: 5px; }
.up-genboxedit__shapetype { flex: none; min-width: 52px; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-genboxedit__annotationrow.is-selected { border-radius: 4px; outline: 1px solid hsl(var(--primary)); outline-offset: 2px; }
.up-genboxedit__tools { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.up-genboxedit__pins { position: absolute; inset: 0; pointer-events: none; }
.up-genboxedit__pins span { position: absolute; transform: translate(-50%, -50%); display: inline-flex; align-items: center; justify-content: center; width: 25px; height: 25px; border-radius: 50%; background: #e11d48; color: white; border: 2px solid white; font-size: 12px; font-weight: 700; line-height: 1; box-shadow: 0 1px 5px rgb(0 0 0 / .35); }
.up-genboxedit__drop img { max-width: 100%; max-height: 330px; display: block; object-fit: contain; }
.up-genboxedit__placeholder { display: flex; flex-direction: column; align-items: center; gap: 6px; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-genboxedit__pickrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.up-genboxedit__pickrow .up-field__hint { min-width: 0; overflow-wrap: anywhere; }
.up-genboxedit__localbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 8px; background: hsl(var(--muted) / .2); }
.up-genboxedit__localtag { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__localbar .up-field__hint { min-width: 0; overflow-wrap: anywhere; }
.up-genboxedit__file { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
.up-genboxedit__pick { cursor: pointer; }
.up-genboxedit__annotationlist { display: flex; flex-direction: column; gap: 5px; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 8px; }
.up-genboxedit__annotationrow { display: flex; align-items: center; gap: 6px; }
.up-genboxedit__annotationrow .up-input { min-width: 0; flex: 1; }
.up-genboxedit__pin { flex: none; width: 21px; height: 21px; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center; background: #e11d48; color: #fff; font-size: 11px; font-weight: 700; }
.up-genboxedit__controls { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxedit__prompthead { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxedit__controls label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxedit__empty { display: flex; flex-direction: column; gap: 6px; align-items: center; text-align: center; color: hsl(var(--muted-foreground)); padding: 32px 12px; font-size: 12px; }
.up-genboxedit__empty strong { color: hsl(var(--foreground)); }
.up-genboxedit__compare { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxedit__compare figure { margin: 0; display: flex; flex-direction: column; gap: 4px; }
.up-genboxedit__compare img { width: 100%; max-height: 390px; object-fit: contain; border-radius: 8px; background: hsl(var(--muted)); }
.up-genboxedit__imgmissing { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; min-height: 220px; padding: 14px; border-radius: 8px; background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); font-size: 12px; text-align: center; }
.up-genboxedit__compare figcaption { text-align: center; font-size: 11px; color: hsl(var(--muted-foreground)); overflow-wrap: anywhere; }
.up-genboxedit__lastprompt { margin: 0; font-size: 12px; line-height: 1.55; color: hsl(var(--muted-foreground)); white-space: pre-wrap; overflow-wrap: anywhere; }
.up-genboxedit__versionactions { display: flex; gap: 6px; flex-wrap: wrap; }
.up-genboxedit__reuselabel { align-self: center; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-genboxedit__history summary { cursor: pointer; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__historylist { display: flex; gap: 5px; overflow: auto; padding-top: 6px; }
.up-genboxedit__historyitem { flex: none; border: 2px solid transparent; border-radius: 7px; background: transparent; padding: 0; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 2px; }
.up-genboxedit__historyitem.is-active { border-color: hsl(var(--primary)); }
.up-genboxedit__historyitem img { width: 55px; height: 55px; object-fit: cover; border-radius: 5px; }
.up-genboxedit__historymissing { display: inline-flex; align-items: center; justify-content: center; width: 55px; height: 55px; border-radius: 5px; background: hsl(var(--muted)); font-size: 10px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__historyitem span { font-size: 10px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__erasebar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 8px; border: 1px dashed hsl(var(--border)); border-radius: 8px; }
.up-genboxedit__erasebar .up-field__hint { min-width: 0; overflow-wrap: anywhere; }
.up-genboxedit__erasepanel { display: flex; flex-direction: column; gap: 8px; padding: 12px; border: 1px solid hsl(var(--border)); border-radius: 10px; background: hsl(var(--muted) / .25); }
.up-genboxedit__erasehead { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-genboxedit__erasehead h3 { margin: 2px 0 0; font-size: 15px; }
.up-genboxedit__erasepreviews { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.up-genboxedit__erasepreviews figure { margin: 0; display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.up-genboxedit__erasepreviews img { width: 100%; height: 150px; object-fit: contain; border-radius: 7px; background: hsl(var(--muted)); }
.up-genboxedit__erasepreviews figcaption { text-align: center; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-genboxedit__erasecontrols { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
.up-genboxedit__erasecontrols label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); min-width: 0; }
.up-genboxedit__erasecontrols select { width: 100%; min-width: 0; }
.up-genboxedit__eraseactions { display: flex; justify-content: flex-end; align-items: center; gap: 6px; flex-wrap: wrap; }
@media (max-width: 1000px) { .up-genboxedit__grid { grid-template-columns: 1fr; } }
@media (max-width: 640px) {
  .up-genboxedit__historybar { align-items: flex-start; }
  .up-genboxedit__annotationrow { flex-wrap: wrap; }
  .up-genboxedit__annotationrow .up-input { flex: 1 1 160px; }
  .up-genboxedit__erasecontrols { grid-template-columns: 1fr; }
  .up-genboxedit__erasepreviews img { height: 120px; }
}
</style>
