<template>
  <div class="up-view up-studio">
    <PageHead eyebrow="INFINITE CANVAS · BETA" title="无限画布">
      <template #actions>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />返回创意工坊</RouterLink>
        <button type="button" class="up-btn" @click="newProject"><UiIcon name="plus" :size="15" />新建画布</button>
      </template>
      把想法写成提示词节点，生成后点结果图「作为参考图」继续编辑；右侧助手会按所选文本模型的 token 用量计费，不会自动生成图片。
    </PageHead>
    <CreativeCloudStatus :status="canvasCloudStatus" :message="canvasCloudMessage" />

    <CreativeGroupSelect class="up-studio__groupselect" />
    <div v-if="pageError" class="up-alert up-alert--warning up-mb16" role="status">
      <UiIcon name="alert" :size="16" /><div class="up-alert__body">{{ pageError }} <button type="button" class="up-linkbtn" @click="reloadModels">重试</button></div>
    </div>

    <div v-if="projects.length" class="up-canvasprojects" aria-label="画布项目">
      <span class="up-field__hint">画布项目</span>
      <select :value="activeProjectId" class="up-input up-canvasprojects__select" aria-label="选择画布项目" @change="switchProjectFromEvent">
        <option v-for="project in projects" :key="project.id" :value="project.id">{{ project.name }}（{{ project.rounds.length }} 节点）</option>
      </select>
      <button type="button" class="up-btn up-btn--sm" @click="newProject"><UiIcon name="plus" :size="13" />新建</button>
      <button type="button" class="up-btn up-btn--sm" @click="renameProject">重命名</button>
      <button type="button" class="up-btn up-btn--sm" @click="duplicateProject">复制</button>
      <button type="button" class="up-btn up-btn--sm" @click="addNote">添加便签</button>
      <button type="button" class="up-btn up-btn--sm" @click="newCanvas">清空当前画布</button>
      <button type="button" class="up-btn up-btn--sm" :disabled="projects.length <= 1" @click="deleteProject">删除</button>
    </div>

    <div class="up-studio__grid">
      <section class="up-studio__canvascol" aria-label="画布">
        <div id="studio-composer" class="up-card up-studio__composer">
          <div class="up-sectionhead">
            <div><p class="up-kicker">NEW PROMPT NODE</p><h2>添加提示词节点</h2></div>
            <span class="up-field__hint">生成前会检查内容合规</span>
          </div>
          <div v-if="referenceUrl" class="up-studiorref">
            <img :src="referenceUrl" alt="当前参考图" />
            <div>
              <strong>当前参考图</strong>
              <span>本节点将调用图片编辑接口，保留原图并应用新提示词。</span>
            </div>
            <button type="button" class="up-linkbtn" @click="clearReference">移除</button>
          </div>
          <label for="studio-prompt" class="up-label">提示词 <span class="up-required">*</span></label>
          <textarea id="studio-prompt" v-model="newPrompt" class="up-textarea up-studio__prompt" rows="4" maxlength="50000" placeholder="描述画面、风格和构图；也可以把右侧助手的提示词带到这里"></textarea>

          <div v-if="imageModels.length" class="up-field up-studio__modelfield">
            <label for="studio-model" class="up-label">{{ referenceUrl ? '参考图编辑模型' : '图像模型' }} <span class="up-required">*</span></label>
            <select id="studio-model" v-model="newModel" class="up-input">
              <option v-for="m in imageModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option>
            </select>
          </div>
          <p v-else-if="imageModelsLoading" class="up-field__hint">正在读取当前操作可用的图像模型…</p>
          <p v-else-if="imageModelsLoaded && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>

          <details class="up-studio__advanced">
            <summary>更多设置</summary>
            <div class="up-studio__advgrid">
              <label>尺寸
                <select v-model="newSize" class="up-input">
                  <option v-for="option in newSizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label>张数
                <select v-model.number="newCount" class="up-input">
                  <option v-for="n in newCountOptions" :key="n" :value="n">{{ n }} 张</option>
                </select>
              </label>
              <label>质量
                <select v-model="newQuality" class="up-input">
                  <option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option>
                </select>
              </label>
            </div>
          </details>
          <div class="up-studio__composerfoot">
            <span class="up-field__hint">使用当前账号余额计费，失败不扣费。</span>
            <button type="button" class="up-btn up-btn--primary" :disabled="!newPrompt.trim() || !newModelAvailable || creating" @click="createRound">
              <UiIcon :name="creating ? 'loader' : 'sparkles'" :size="16" />{{ creating ? '正在生成…' : '生成新节点' }}
            </button>
          </div>
        </div>

        <div v-if="!rounds.length && !notes.length" class="up-studio__empty">
          <UiIcon name="sparkles" :size="32" />
          <strong>画布还是空的</strong>
          <span>先在上方写一个提示词，点「生成新节点」；结果出来后可以拖动画布节点，也可以用结果图继续编辑。</span>
          <button type="button" class="up-btn up-btn--sm" @click="toggleLibrary">从素材库选择</button>
        </div>
        <div v-if="rounds.length || notes.length || canUndo || canRedo" class="up-studio__canvastools">
          <span class="up-field__hint">画布背景</span>
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': background === 'dots' }" @click="background = 'dots'">点阵</button>
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': background === 'grid' }" @click="background = 'grid'">网格</button>
          <button type="button" class="up-btn up-btn--sm" :class="{ 'up-btn--primary': background === 'plain' }" @click="background = 'plain'">空白</button>
          <span class="up-field__hint">缩放</span>
          <button type="button" class="up-btn up-btn--sm" aria-label="缩小画布" @click="setZoom(zoom - 0.25)">−</button>
          <button type="button" class="up-btn up-btn--sm" aria-label="重置缩放" @click="resetView">{{ Math.round(zoom * 100) }}%</button>
          <button type="button" class="up-btn up-btn--sm" aria-label="放大画布" @click="setZoom(zoom + 0.25)">＋</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canUndo" @click="undo">撤销</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!canRedo" @click="redo">重做</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!rounds.length" @click="toggleSelectAll">{{ allSelected ? '取消全选' : '全选' }}</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length" @click="removeSelected">删除选中{{ selectedIds.length ? ` (${selectedIds.length})` : '' }}</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length" @click="retrySelected">重试选中{{ selectedIds.length ? ` (${selectedIds.length})` : '' }}</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!selectedIds.length" @click="copySelected">复制选中</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!clipboardCount" @click="pasteCopied">粘贴{{ clipboardCount ? ` (${clipboardCount})` : '' }}</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="!rounds.length" title="按当前顺序整理为 3 列网格（可撤销）" @click="arrangeLayout">整理布局</button>
          <button type="button" class="up-btn up-btn--sm" @click="toggleLibrary">素材库</button>
          <span class="up-studio__toolspacer"></span>
          <span class="up-field__hint">Shift+拖拽空白框选</span>
          <button type="button" class="up-btn up-btn--sm" @click="exportCanvas">导出画布</button>
          <button type="button" class="up-btn up-btn--sm" @click="importInput?.click()">导入画布</button>
          <input ref="importInput" class="up-studio__file" type="file" accept="application/json,.json" @change="importCanvas" />
        </div>
        <div v-if="selectedNodeCount >= 2" class="up-studio__aligntools" role="toolbar" aria-label="对齐与等距分布">
          <span class="up-field__hint">对齐与分布（{{ selectedNodeCount }} 个节点）</span>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的左边缘对齐到最左侧边界（可撤销）" aria-label="左对齐" @click="alignSelected('left')">左对齐</button>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的水平中线对齐到选中区域中心（可撤销）" aria-label="水平居中" @click="alignSelected('hcenter')">水平居中</button>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的右边缘对齐到最右侧边界（可撤销）" aria-label="右对齐" @click="alignSelected('right')">右对齐</button>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的上边缘对齐到最上方边界（可撤销）" aria-label="顶对齐" @click="alignSelected('top')">顶对齐</button>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的垂直中线对齐到选中区域中心（可撤销）" aria-label="垂直居中" @click="alignSelected('vcenter')">垂直居中</button>
          <button type="button" class="up-btn up-btn--sm" title="将选中节点的下边缘对齐到最下方边界（可撤销）" aria-label="底对齐" @click="alignSelected('bottom')">底对齐</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="selectedNodeCount < 3" :title="selectedNodeCount < 3 ? '等距分布至少需要选择 3 个节点' : '在水平方向（X 轴）等距分布，首尾边界保持不动，可撤销'" aria-label="水平等距分布" @click="distributeSelected('x')">水平等距分布</button>
          <button type="button" class="up-btn up-btn--sm" :disabled="selectedNodeCount < 3" :title="selectedNodeCount < 3 ? '等距分布至少需要选择 3 个节点' : '在垂直方向（Y 轴）等距分布，首尾边界保持不动，可撤销'" aria-label="垂直等距分布" @click="distributeSelected('y')">垂直等距分布</button>
          <span class="up-field__hint">只作用于选中的提示词节点，便签不移动</span>
        </div>
        <div v-if="showLibrary" class="up-canvaslibrary">
          <div class="up-canvaslibrary__head">
            <div><p class="up-kicker">ASSET LIBRARY</p><strong>画布素材库</strong><span class="up-field__hint">来自 图像工坊 · 媒体库（本地）</span></div>
            <div class="up-canvaslibrary__headactions"><RouterLink to="/genbox/library" class="up-btn up-btn--sm">管理媒体库</RouterLink><button type="button" class="up-linkbtn" @click="showLibrary = false">关闭</button></div>
          </div>
          <p v-if="!libraryItems.length" class="up-field__hint">还没有素材：在 图像工坊多模型对比或精准改图点「存入媒体库」，这里就会出现。</p>
          <div v-else class="up-canvaslibrary__grid">
            <article v-for="item in libraryItems.slice(0, 12)" :key="item.id" class="up-canvaslibrary__item">
              <img :src="item.url" alt="素材预览" loading="lazy" />
              <p>{{ item.prompt || '（无提示词）' }}</p>
              <div><button type="button" class="up-linkbtn" @click="useLibraryReference(item)">作为参考图</button><button type="button" class="up-linkbtn" @click="useLibraryPrompt(item)">填入提示词</button></div>
            </article>
          </div>
        </div>
        <div v-if="rounds.length" class="up-minimaprow">
          <span class="up-field__hint">小地图（点击跳转）</span>
          <div class="up-studiominimap" :style="{ width: `${miniWidth}px`, height: `${miniHeight}px` }" aria-label="画布小地图" @click="onMiniClick">
            <button v-for="round in rounds" :key="round.id" type="button" class="up-studiominimap__node" :style="{ left: `${round.x * miniScale}px`, top: `${round.y * miniScale}px`, width: `${Math.max(3, 354 * miniScale)}px`, height: `${Math.max(5, 120 * miniScale)}px` }" :aria-label="`跳转到节点：${round.prompt.slice(0, 40)}`" @click.stop="jumpToNode(round)"></button>
            <span class="up-studiominimap__viewport" :style="miniViewportStyle"></span>
          </div>
        </div>
        <div ref="canvasEl" v-if="rounds.length || notes.length" class="up-studiocanvas" :class="`is-bg-${background}`" :style="{ height: `${Math.round(canvasHeight * zoom)}px` }" aria-label="提示词节点画布" @scroll.passive="syncViewport" @pointerdown="startPan" @wheel="onWheel">
          <div class="up-studiocanvas__inner" :style="{ width: `${canvasWidth}px`, height: `${canvasHeight}px`, transform: `scale(${zoom})` }">
          <svg v-if="edges.length" class="up-studioedges" :width="canvasWidth" :height="canvasHeight" :viewBox="`0 0 ${canvasWidth} ${canvasHeight}`" aria-hidden="true">
            <defs><marker id="studio-edge-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0,0 L6,3 L0,6 z" fill="currentColor" /></marker></defs>
            <line v-for="edge in edges" :key="edge.id" :data-edge-id="edge.id" :class="{ 'is-lineage': lineage.edges.has(edge.id), 'is-dimmed': lineage.active && !lineage.edges.has(edge.id) }" :x1="edge.x1" :y1="edge.y1" :x2="edge.x2" :y2="edge.y2" marker-end="url(#studio-edge-arrow)" />
          </svg>
          <div v-if="selectionBox" class="up-studioselection" :style="selectionBoxStyle"></div>
          <div v-for="note in notes" :key="note.id" class="up-canvasnote" :style="{ left: `${note.x}px`, top: `${note.y}px` }" @pointerdown="startNoteDrag($event, note)">
            <button type="button" class="up-canvasnote__del" aria-label="删除便签" title="删除便签" @click.stop="removeNote(note.id)">×</button>
            <span class="up-canvasnote__handle">便签 · 拖动</span>
            <textarea v-model="note.text" class="up-canvasnote__text" aria-label="便签内容" rows="3" maxlength="2000" placeholder="写点提示或想法…" @pointerdown.stop @click.stop></textarea>
          </div>
          <article v-for="(round, index) in rounds" :key="round.id" class="up-canvasnode" :class="[`is-${round.status}`, { 'is-selected': selectedIds.includes(round.id), 'is-hovered': hoveredNodeId === round.id, 'is-lineage': lineage.parents.has(round.id) || lineage.children.has(round.id), 'is-upstream': lineage.parents.has(round.id), 'is-downstream': lineage.children.has(round.id) }]" :style="{ left: `${round.x}px`, top: `${round.y}px` }" @click="onNodeClick($event, round)" @pointerenter="setHoveredNode(round.id)" @pointerleave="clearHoveredNode(round.id)">
            <header class="up-canvasnode__head" @pointerdown="startDrag($event, round)">
              <div class="up-canvasnode__headleft">
                <button type="button" class="up-canvasnode__select" :aria-label="selectedIds.includes(round.id) ? '取消选择节点' : '选择节点'" :aria-pressed="selectedIds.includes(round.id)" @click.stop="toggleSelected(round.id)"><span v-if="selectedIds.includes(round.id)">✓</span></button>
                <span class="up-kicker">PROMPT {{ index + 1 }}</span>
                <span v-if="lineage.parents.has(round.id) || lineage.children.has(round.id)" class="up-canvasnode__lineage">{{ lineage.parents.has(round.id) ? (lineage.children.has(round.id) ? '上游·下游' : '上游') : '下游' }}</span>
              </div>
              <button type="button" class="up-canvasnode__del" aria-label="删除这个节点" title="删除节点" @click.stop="removeRound(round.id)"><UiIcon name="x" :size="14" /></button>
            </header>
            <div v-if="round.refUrl" class="up-canvasnode__ref">
              <img :src="round.refUrl" alt="参考图" />
              <span>参考图</span>
            </div>
            <p class="up-canvasnode__prompt">{{ round.prompt }}</p>
            <p class="up-canvasnode__meta">{{ round.model }}<template v-if="round.size"> · {{ round.size }}</template> · {{ round.n }} 张</p>
            <p v-if="round.parentId" class="up-canvasnode__linkmeta">来自上游节点 <button type="button" class="up-linkbtn" @click.stop="unlinkParent(round)">断开来源</button></p>
            <div v-if="round.status === 'running'" class="up-canvasnode__wait"><UiIcon name="loader" :size="18" /><span>正在生成，通常需要几十秒…</span></div>
            <div v-else-if="round.status === 'error'" class="up-alert up-alert--warning" role="alert">
              <UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ round.error }}</div>
            </div>
            <div v-else-if="round.images.length" class="up-canvasnode__images" :class="{ 'is-multi': round.images.length > 1 }">
              <figure v-for="(url, imageIndex) in round.images" :key="url">
                <img :src="url" :alt="`节点 ${index + 1} 生成结果 ${imageIndex + 1}`" loading="lazy" />
                <figcaption>
                  <button type="button" class="up-linkbtn" @click="useAsReference(url, round.id)">作为参考图</button>
                  <button type="button" class="up-linkbtn" @click="saveImageToLibrary(round, url)">存媒体库</button>
                  <a :href="url" :download="`qingmeng-canvas-${index + 1}-${imageIndex + 1}.png`" class="up-link">下载</a>
                  <a :href="url" target="_blank" rel="noopener noreferrer" class="up-link">原图</a>
                </figcaption>
              </figure>
            </div>
            <div class="up-canvasnode__actions">
              <button type="button" class="up-btn up-btn--sm" :disabled="round.status === 'running'" @click="runRound(round)">{{ round.status === 'done' ? '重新生成' : '重试' }}</button>
              <button type="button" class="up-btn up-btn--sm" @click="prepareAssistant(round.prompt)">让助手改写</button>
            </div>
          </article>
          </div>
        </div>
      </section>

      <aside class="up-card up-assistant" aria-label="创意助手">
        <div class="up-sectionhead">
          <div><p class="up-kicker">CREATIVE AGENT</p><h2>创意助手</h2></div>
          <button type="button" class="up-linkbtn" @click="clearChat">清空对话</button>
        </div>
        <p class="up-field__hint">用自然语言提出想法或修改要求。助手会返回一段可提交的提示词，点「带入画布」后再决定何时生成；助手调用本身按所选文本模型的 token 用量计费，实际以调用账单为准。</p>
        <label v-if="chatModels.length" class="up-assistant__model">助手文本模型
          <select v-model="chatModel" class="up-input">
            <option v-for="m in chatModels" :key="m.model" :value="m.model">{{ m.display_name || m.model }} · {{ priceText(m) }}</option>
          </select>
        </label>
        <p v-if="chatModelsLoading && !chatModels.length" class="up-field__hint">正在读取可用文本模型…</p>
        <p v-else-if="chatModelsLoaded && !chatModels.length && !chatModelsError" class="up-field__hint">{{ chatModelsEmptyMessage }}</p>
        <p v-if="assistantPriceHint" class="up-field__hint">{{ assistantPriceHint }}</p>
        <div v-if="chat.length" class="up-assistant__log">
          <div v-for="m in chat" :key="m.id" class="up-assistant__msg" :class="`is-${m.role}`">
            <span class="up-assistant__role">{{ m.role === 'user' ? '你' : '助手' }}</span>
            <p>{{ m.content }}</p>
            <pre v-if="m.prompt" class="up-assistant__prompt">{{ m.prompt }}</pre>
            <div v-if="m.prompt" class="up-assistant__actions">
              <button type="button" class="up-btn up-btn--sm up-btn--primary" @click="applyAssistantPrompt(m.prompt)">带入画布</button>
              <button type="button" class="up-btn up-btn--sm" :disabled="!newModelAvailable" @click="generateFromAssistant(m.prompt)">直接生成</button>
            </div>
          </div>
        </div>
        <p v-else class="up-hint">例如：「帮我画一只在雨夜街灯下的橘猫，水彩插画，暖色灯光，竖版。」<br>也可以：「把刚才的图改成水彩风格，保留构图。」</p>
        <div v-if="assistantError" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ assistantError }}</div></div>
        <form class="up-assistant__form" @submit.prevent="askAssistant">
          <label for="studio-assistant">告诉助手你想画什么</label>
          <textarea id="studio-assistant" v-model="assistantText" class="up-textarea" rows="3" maxlength="4000" placeholder="描述想法，或说要怎么修改已有画面"></textarea>
          <button type="submit" class="up-btn up-btn--primary" :disabled="assistantBusy || !assistantText.trim() || !chatModelAvailable"><UiIcon :name="assistantBusy ? 'loader' : 'sparkles'" :size="15" />{{ assistantBusy ? '思考中…' : '问助手' }}</button>
        </form>
      </aside>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import CreativeCloudStatus from '../components/CreativeCloudStatus.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import { cancelWorkshopTaskPolls, errorMessage, isWorkshopTaskCancelled, workshopApi } from '../api'
import { creativeCatalogEmptyMessage, ensureCreativeCatalog, useCreativeCatalog } from '../composables/useCreativeCatalog'
import { useCreativeCloudState } from '../composables/useCreativeCloudState'
import { normalizeModelCapabilities, useModelCapabilities } from '../composables/useModelCapabilities'
import { readCreativeItem, writeCreativeItem } from '../creativeStorage'
import { priceIsFree, priceText } from '../format'
import { addGenBoxLibrary, listGenBoxLibrary, subscribeGenBoxLibrary, type GenBoxLibraryItem } from '../genboxLibrary'
import { useUserAuthStore } from '../stores/auth'
import { toastError, toastSuccess } from '../toast'
import type { CreativeOperation } from '../types'

type RoundStatus = 'running' | 'done' | 'error'
type CanvasRound = {
  id: string
  prompt: string
  model: string
  n: number
  size: string
  quality: string
  refUrl: string
  images: string[]
  status: RoundStatus
  error: string
  x: number
  y: number
  parentId?: string
}
type ChatItem = { id: string; role: 'user' | 'assistant'; content: string; prompt: string }
type CanvasNote = { id: string; text: string; x: number; y: number }
type CanvasProject = { id: string; name: string; rounds: CanvasRound[]; chat: ChatItem[]; notes: CanvasNote[]; background: 'dots' | 'grid' | 'plain'; updatedAt: number }
type CanvasBox = { round: CanvasRound; x: number; y: number; w: number; h: number }
type AlignMode = 'left' | 'hcenter' | 'right' | 'top' | 'vcenter' | 'bottom'
type LineageState = { active: boolean; focus: Set<string>; parents: Set<string>; children: Set<string>; edges: Set<string> }

function normalizeCanvasRounds(raw: unknown): CanvasRound[] {
  const list = Array.isArray(raw) ? raw : []
  return list
    .filter((round: any) => round && typeof round.prompt === 'string')
    .map((round: any): CanvasRound => ({
      ...round,
      images: Array.isArray(round.images) ? round.images : [],
      status: round.status === 'running' ? 'error' : (round.status || 'error'),
      error: round.status === 'running' ? '上次页面刷新中断了生成，请点重试' : (round.error || ''),
      n: Number(round.n) || 1,
      x: Number(round.x) || 30,
      y: Number(round.y) || 30,
    }))
}
function normalizeCanvasChat(raw: unknown): ChatItem[] {
  const list = Array.isArray(raw) ? raw : []
  return list
    .filter((message: any) => message && (message.role === 'user' || message.role === 'assistant'))
    .slice(-24) as ChatItem[]
}
function normalizeCanvasNotes(raw: unknown): CanvasNote[] {
  const list = Array.isArray(raw) ? raw : []
  return list
    .filter((note: any) => note && typeof note.text === 'string')
    .map((note: any): CanvasNote => ({
      id: typeof note.id === 'string' ? note.id : id(),
      text: note.text,
      x: Number(note.x) || 30,
      y: Number(note.y) || 30,
    }))
}
function normalizeCanvasBackground(raw: unknown): 'dots' | 'grid' | 'plain' {
  return raw === 'grid' || raw === 'plain' ? raw : 'dots'
}
function normalizeCanvasProjects(raw: unknown): CanvasProject[] {
  const list = Array.isArray(raw) ? raw : []
  return list
    .filter((item: any) => item && typeof item.id === 'string' && typeof item.name === 'string' && Array.isArray(item.rounds))
    .map((item: any): CanvasProject => ({
      id: item.id,
      name: item.name,
      rounds: normalizeCanvasRounds(item.rounds),
      chat: Array.isArray(item.chat) ? item.chat : [],
      notes: normalizeCanvasNotes(item.notes),
      background: item.background === 'grid' || item.background === 'plain' ? item.background : 'dots',
      updatedAt: Number(item.updatedAt) || Date.now(),
    }))
}
function normalizeCanvasActiveProject(raw: unknown): string {
  return typeof raw === 'string' ? raw : ''
}

const ROUNDS_KEY = 'qm_workshop_canvas_rounds_v1'
const CHAT_KEY = 'qm_workshop_canvas_chat_v1'
const BG_KEY = 'qm_workshop_canvas_bg_v1'
const NOTES_KEY = 'qm_workshop_canvas_notes_v1'
const PROJECTS_KEY = 'qm_workshop_canvas_projects_v1'
const ACTIVE_PROJECT_KEY = 'qm_workshop_canvas_active_project_v1'
const auth = useUserAuthStore()
const route = useRoute()
const rounds = ref<CanvasRound[]>([])
const chat = ref<ChatItem[]>([])
const notes = ref<CanvasNote[]>([])
const newPrompt = ref('')
const newModel = ref('')
const newSize = ref('')
const newCount = ref(1)
const newQuality = ref('auto')
const referenceUrl = ref('')
const referenceSourceId = ref('')
const creating = ref(false)
const assistantText = ref('')
const assistantError = ref('')
const assistantBusy = ref(false)
const chatModel = ref('')
const imageOperation = computed<CreativeOperation>(() => (referenceUrl.value ? 'image.edit' : 'image.generate'))
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
  ensureLoaded: ensureImageModels,
} = useCreativeCatalog(imageOperation, newModel)
const {
  items: chatModels,
  loading: chatModelsLoading,
  error: chatModelsError,
  loaded: chatModelsLoaded,
  emptyMessage: chatModelsEmptyMessage,
  reload: reloadChatModels,
  ensureLoaded: ensureChatModels,
} = useCreativeCatalog('chat.complete', chatModel)
const { sizeOptions: newSizeOptions, countOptions: newCountOptions } = useModelCapabilities(
  imageModels,
  newModel,
  newSize,
  newCount,
)
const pageError = computed(() => imageModelsError.value || chatModelsError.value || '')
const newModelAvailable = computed(
  () => !!newModel.value && imageModels.value.some((model) => model.model === newModel.value),
)
const chatModelAvailable = computed(
  () => !!chatModel.value && chatModels.value.some((model) => model.model === chatModel.value),
)
function reloadModels(): void {
  void reloadImageModels()
  void reloadChatModels()
}
const activeChatModel = computed(() => chatModels.value.find((m) => m.model === chatModel.value) || null)
const assistantPriceHint = computed(() => {
  const model = activeChatModel.value
  if (!model) return ''
  if (priceIsFree(model)) return '当前文本模型免费，助手调用不产生文本模型费用。'
  return `助手调用按该文本模型 token 用量计费（${priceText(model)}），实际金额以调用账单为准。`
})
const draggedId = ref('')
const background = ref<'dots' | 'grid' | 'plain'>('dots')
const projects = ref<CanvasProject[]>([])
const activeProjectId = ref('')
const zoom = ref(1)
const canvasEl = ref<HTMLElement | null>(null)
const selectedIds = ref<string[]>([])
const hoveredNodeId = ref('')
// `.up-canvasnode` is a fixed-width card; its height follows the content.
// Measure the rendered node and fall back to these layout constants when no
// layout box exists (unmounted/hidden), so alignment never works with NaN.
const NODE_FALLBACK_WIDTH = 354
const NODE_FALLBACK_HEIGHT = 160
const selectionBox = ref<{ x1: number; y1: number; x2: number; y2: number } | null>(null)
const selectionBoxStyle = computed(() => {
  const box = selectionBox.value
  if (!box) return {}
  return {
    left: `${Math.min(box.x1, box.x2)}px`, top: `${Math.min(box.y1, box.y2)}px`,
    width: `${Math.abs(box.x2 - box.x1)}px`, height: `${Math.abs(box.y2 - box.y1)}px`,
  }
})
const selectedNodes = computed(() => rounds.value.filter((round) => selectedIds.value.includes(round.id)))
const selectedNodeCount = computed(() => selectedNodes.value.length)
const allSelected = computed(() => rounds.value.length > 0 && rounds.value.every((r) => selectedIds.value.includes(r.id)))
const clipboardText = ref('')
const clipboardCount = computed(() => {
  try {
    const parsed = JSON.parse(clipboardText.value || '[]')
    return Array.isArray(parsed) ? parsed.length : 0
  } catch { return 0 }
})
const showLibrary = ref(false)
const libraryItems = ref<GenBoxLibraryItem[]>([])
const undoStack = ref<string[]>([])
const redoStack = ref<string[]>([])
const canUndo = computed(() => undoStack.value.length > 1)
const canRedo = computed(() => redoStack.value.length > 0)
let historyTimer: number | null = null
let historyGuard = false
const importInput = ref<HTMLInputElement | null>(null)

const canvasCloud = useCreativeCloudState({
  channels: [
    {
      namespace: 'canvas_projects',
      readState: () => projects.value,
      applyState: (value) => { projects.value = normalizeCanvasProjects(value) },
      writeLocal: (value) => { writeCreativeItem(PROJECTS_KEY, JSON.stringify(value), auth.user?.id) },
      normalize: normalizeCanvasProjects,
      shouldSeed: (value) => value.length > 0,
    },
    {
      namespace: 'canvas_active_project',
      readState: () => activeProjectId.value,
      applyState: (value) => { activeProjectId.value = normalizeCanvasActiveProject(value) },
      writeLocal: (value) => { writeCreativeItem(ACTIVE_PROJECT_KEY, value, auth.user?.id) },
      normalize: normalizeCanvasActiveProject,
      shouldSeed: (value) => !!value,
    },
    {
      namespace: 'canvas_rounds',
      readState: () => rounds.value,
      applyState: (value) => { rounds.value = normalizeCanvasRounds(value) },
      writeLocal: (value) => { writeCreativeItem(ROUNDS_KEY, JSON.stringify(value), auth.user?.id) },
      normalize: normalizeCanvasRounds,
      shouldSeed: (value) => value.length > 0,
    },
    {
      namespace: 'canvas_chat',
      readState: () => chat.value,
      applyState: (value) => { chat.value = normalizeCanvasChat(value) },
      writeLocal: (value) => { writeCreativeItem(CHAT_KEY, JSON.stringify(value.slice(-24)), auth.user?.id) },
      normalize: normalizeCanvasChat,
      shouldSeed: (value) => value.length > 0,
    },
    {
      namespace: 'canvas_notes',
      readState: () => notes.value,
      applyState: (value) => { notes.value = normalizeCanvasNotes(value) },
      writeLocal: (value) => { writeCreativeItem(NOTES_KEY, JSON.stringify(value), auth.user?.id) },
      normalize: normalizeCanvasNotes,
      shouldSeed: (value) => value.length > 0,
    },
    {
      namespace: 'canvas_bg',
      readState: () => background.value,
      applyState: (value) => { background.value = normalizeCanvasBackground(value) },
      writeLocal: (value) => { writeCreativeItem(BG_KEY, value, auth.user?.id) },
      normalize: normalizeCanvasBackground,
    },
  ],
  getUserId: () => auth.user?.id || undefined,
  afterLoad: ({ loadedNamespaces }) => reconcileCanvasCloudState(loadedNamespaces),
})
const { status: canvasCloudStatus, message: canvasCloudMessage } = canvasCloud
let stopLibrarySubscription: (() => void) | null = null

let drag: { id: string; sx: number; sy: number; ox: number; oy: number } | null = null
let pan: { sx: number; sy: number; sl: number; st: number } | null = null
let boxStart: { x: number; y: number } | null = null
let noteDrag: { id: string; sx: number; sy: number; ox: number; oy: number } | null = null

const canvasHeight = computed(() => Math.max(620, ...rounds.value.map((r) => Math.max(0, Number(r.y) || 0) + 360), ...notes.value.map((n) => Math.max(0, Number(n.y) || 0) + 160)))
const canvasWidth = computed(() => Math.max(760, ...rounds.value.map((r) => Math.max(0, Number(r.x) || 0) + 390), ...notes.value.map((n) => Math.max(0, Number(n.x) || 0) + 260)))
const edges = computed(() => {
  const byId = new Map(rounds.value.map((round) => [round.id, round]))
  return rounds.value
    .filter((round) => round.parentId && byId.has(round.parentId))
    .map((round) => {
      const parent = byId.get(round.parentId as string) as CanvasRound
      return { id: `${parent.id}->${round.id}`, x1: parent.x + 177, y1: parent.y + 145, x2: round.x + 177, y2: round.y + 25 }
    })
})
const lineage = computed<LineageState>(() => {
  const ids = new Set(rounds.value.map((round) => round.id))
  const focus = new Set<string>()
  if (hoveredNodeId.value && ids.has(hoveredNodeId.value)) focus.add(hoveredNodeId.value)
  else for (const idValue of selectedIds.value) if (ids.has(idValue)) focus.add(idValue)
  const parents = new Set<string>()
  const children = new Set<string>()
  const activeEdges = new Set<string>()
  for (const round of rounds.value) {
    const parentId = round.parentId || ''
    if (!parentId || !ids.has(parentId)) continue
    const edgeId = `${parentId}->${round.id}`
    if (focus.has(round.id)) {
      activeEdges.add(edgeId)
      if (!focus.has(parentId)) parents.add(parentId)
    }
    if (focus.has(parentId)) {
      activeEdges.add(edgeId)
      if (!focus.has(round.id)) children.add(round.id)
    }
  }
  return { active: focus.size > 0, focus, parents, children, edges: activeEdges }
})
const viewport = ref({ left: 0, top: 0, width: 0, height: 0 })
const miniScale = computed(() => Math.min(200 / canvasWidth.value, 110 / canvasHeight.value))
const miniWidth = computed(() => Math.max(60, Math.round(canvasWidth.value * miniScale.value)))
const miniHeight = computed(() => Math.max(50, Math.round(canvasHeight.value * miniScale.value)))
const miniViewportStyle = computed(() => ({
  left: `${(viewport.value.left / zoom.value) * miniScale.value}px`,
  top: `${(viewport.value.top / zoom.value) * miniScale.value}px`,
  width: `${Math.min(canvasWidth.value, viewport.value.width / zoom.value) * miniScale.value}px`,
  height: `${Math.min(canvasHeight.value, viewport.value.height / zoom.value) * miniScale.value}px`,
}))
function syncViewport(): void {
  const el = canvasEl.value
  if (!el) return
  viewport.value = { left: el.scrollLeft, top: el.scrollTop, width: el.clientWidth, height: el.clientHeight }
}
function jumpToNode(round: CanvasRound): void {
  const el = canvasEl.value
  if (!el) return
  el.scrollTo({ left: Math.max(0, round.x * zoom.value - 60), top: Math.max(0, round.y * zoom.value - 60), behavior: 'smooth' })
}
function onMiniClick(event: MouseEvent): void {
  const el = canvasEl.value
  if (!el) return
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const pointX = ((event.clientX - rect.left) / miniScale.value) * zoom.value
  const pointY = ((event.clientY - rect.top) / miniScale.value) * zoom.value
  el.scrollTo({ left: Math.max(0, pointX - el.clientWidth / 2), top: Math.max(0, pointY - el.clientHeight / 2), behavior: 'smooth' })
}
function id(): string { return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}` }
function loadArray<T>(key: string): T[] {
  try {
    const value = JSON.parse(readCreativeItem(key, auth.user?.id) || '[]')
    return Array.isArray(value) ? value : []
  } catch { return [] }
}
function saveState(): void {
  try {
    writeCreativeItem(ROUNDS_KEY, JSON.stringify(rounds.value), auth.user?.id)
    writeCreativeItem(CHAT_KEY, JSON.stringify(chat.value.slice(-24)), auth.user?.id)
    writeCreativeItem(BG_KEY, background.value, auth.user?.id)
    writeCreativeItem(NOTES_KEY, JSON.stringify(notes.value), auth.user?.id)
    if (activeProjectId.value) {
      const project = projects.value.find((item) => item.id === activeProjectId.value)
      if (project) {
        project.rounds = JSON.parse(JSON.stringify(rounds.value)) as CanvasRound[]
        project.chat = JSON.parse(JSON.stringify(chat.value.slice(-24))) as ChatItem[]
        project.notes = JSON.parse(JSON.stringify(notes.value)) as CanvasNote[]
        project.background = background.value
        project.updatedAt = Date.now()
      }
      writeCreativeItem(PROJECTS_KEY, JSON.stringify(projects.value), auth.user?.id)
      writeCreativeItem(ACTIVE_PROJECT_KEY, activeProjectId.value, auth.user?.id)
    }
  } catch { /* storage can be unavailable in private windows */ }
  canvasCloud.schedule()
}

function restoreState(): void {
  rounds.value = normalizeCanvasRounds(loadArray(ROUNDS_KEY))
  chat.value = normalizeCanvasChat(loadArray(CHAT_KEY))
  notes.value = normalizeCanvasNotes(loadArray(NOTES_KEY))
  const bg = readCreativeItem(BG_KEY, auth.user?.id)
  if (bg === 'dots' || bg === 'grid' || bg === 'plain') background.value = bg
  if (rounds.value.some((r) => r.status === 'error')) saveState()
}

function cloneProjectData<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function applyProject(project: CanvasProject): void {
  rounds.value = cloneProjectData(project.rounds || [])
  chat.value = cloneProjectData(project.chat || [])
  notes.value = cloneProjectData(project.notes || [])
  background.value = project.background || 'dots'
  selectedIds.value = []
  hoveredNodeId.value = ''
  showLibrary.value = false
  referenceUrl.value = ''
  referenceSourceId.value = ''
}

function restoreProjects(): void {
  try {
    const raw = JSON.parse(readCreativeItem(PROJECTS_KEY, auth.user?.id) || '[]')
    projects.value = normalizeCanvasProjects(raw)
  } catch { projects.value = [] }
  if (!projects.value.length) {
    projects.value = [{
      id: id(), name: '画布 1', rounds: cloneProjectData(rounds.value), chat: cloneProjectData(chat.value), notes: cloneProjectData(notes.value),
      background: background.value, updatedAt: Date.now(),
    }]
    activeProjectId.value = projects.value[0].id
    saveState()
    return
  }
  let storedActive = ''
  storedActive = readCreativeItem(ACTIVE_PROJECT_KEY, auth.user?.id) || ''
  activeProjectId.value = projects.value.some((item) => item.id === storedActive) ? storedActive : projects.value[0].id
  const active = projects.value.find((item) => item.id === activeProjectId.value)
  if (active) applyProject(active)
  saveState()
}

function reconcileCanvasCloudState(loadedNamespaces: string[]): void {
  if (!projects.value.length) {
    projects.value = [{
      id: id(), name: '画布 1', rounds: cloneProjectData(rounds.value), chat: cloneProjectData(chat.value.slice(-24)), notes: cloneProjectData(notes.value),
      background: background.value, updatedAt: Date.now(),
    }]
  }
  let active = projects.value.find((item) => item.id === activeProjectId.value)
  if (!active) {
    active = projects.value[0]
    activeProjectId.value = active.id
  }
  // A first-release client may only have written canvas_projects; the active
  // project snapshot is the best fallback for the per-view channels it omitted.
  if (!loadedNamespaces.includes('canvas_rounds')) rounds.value = cloneProjectData(active.rounds || [])
  if (!loadedNamespaces.includes('canvas_chat')) chat.value = cloneProjectData(active.chat || [])
  if (!loadedNamespaces.includes('canvas_notes')) notes.value = cloneProjectData(active.notes || [])
  if (!loadedNamespaces.includes('canvas_bg')) background.value = normalizeCanvasBackground(active.background)
  selectedIds.value = []
  hoveredNodeId.value = ''
  saveState()
  initHistory()
  void nextTick(syncViewport)
}

function switchProject(idValue: string): void {
  if (idValue === activeProjectId.value) return
  if (rounds.value.some((round) => round.status === 'running')) {
    toastError('有节点正在生成，完成后再切换画布')
    return
  }
  const target = projects.value.find((item) => item.id === idValue)
  if (!target) return
  saveState()
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  activeProjectId.value = idValue
  applyProject(target)
  initHistory()
  saveState()
  toastSuccess(`已切换到「${target.name}」`)
  void nextTick(syncViewport)
}
function switchProjectFromEvent(event: Event): void {
  const target = event.target as HTMLSelectElement
  const chosen = target.value
  switchProject(chosen)
  if (activeProjectId.value !== chosen) target.value = activeProjectId.value
}
function newProject(): void {
  if (rounds.value.some((round) => round.status === 'running')) {
    toastError('有节点正在生成，完成后再新建画布')
    return
  }
  saveState()
  let number = projects.value.length + 1
  while (projects.value.some((item) => item.name === `画布 ${number}`)) number += 1
  const project: CanvasProject = {
    id: id(), name: `画布 ${number}`, rounds: [], chat: [], notes: [], background: 'dots', updatedAt: Date.now(),
  }
  projects.value.push(project)
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  activeProjectId.value = project.id
  applyProject(project)
  initHistory()
  saveState()
  toastSuccess(`已新建「${project.name}」`)
  void nextTick(syncViewport)
}
function renameProject(): void {
  const current = projects.value.find((item) => item.id === activeProjectId.value)
  if (!current) return
  const value = window.prompt('画布名称', current.name)
  if (value === null) return
  const name = value.trim().slice(0, 40)
  if (!name) { toastError('画布名称不能为空'); return }
  current.name = name
  saveState()
  toastSuccess(`画布已重命名为「${name}」`)
}
function duplicateProject(): void {
  const current = projects.value.find((item) => item.id === activeProjectId.value)
  if (!current) return
  if (rounds.value.some((round) => round.status === 'running')) { toastError('有节点正在生成，完成后再复制画布'); return }
  saveState()
  const base = current.name.replace(/ 副本( \d+)?$/, '')
  let name = `${base} 副本`
  let number = 2
  while (projects.value.some((item) => item.name === name)) name = `${base} 副本 ${number++}`
  const copy: CanvasProject = {
    id: id(), name, rounds: cloneProjectData(rounds.value), chat: cloneProjectData(chat.value.slice(-24)), notes: cloneProjectData(notes.value),
    background: background.value, updatedAt: Date.now(),
  }
  projects.value.push(copy)
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  activeProjectId.value = copy.id
  initHistory()
  saveState()
  toastSuccess(`已复制为「${name}」`)
  void nextTick(syncViewport)
}
function deleteProject(): void {
  if (projects.value.length <= 1) { toastError('至少保留一个画布'); return }
  if (rounds.value.some((round) => round.status === 'running')) { toastError('有节点正在生成，完成后再删除画布'); return }
  const current = projects.value.find((item) => item.id === activeProjectId.value)
  if (!current) return
  if (!window.confirm(`删除画布「${current.name}」吗？其中的节点和对话会一并删除。`)) return
  projects.value = projects.value.filter((item) => item.id !== current.id)
  const next = projects.value[0]
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  activeProjectId.value = next.id
  applyProject(next)
  initHistory()
  saveState()
  toastSuccess(`已删除「${current.name}」，切换到「${next.name}」`)
  void nextTick(syncViewport)
}

async function loadFromQuery(): Promise<void> {
  const from = String(route.query.from || '').trim()
  if (!from) return
  try {
    const result = await workshopApi.item(from)
    const item = result.item
    if (!newPrompt.value) newPrompt.value = item.prompt || ''
    if (item.model && imageModels.value.some((m) => m.model === item.model)) newModel.value = item.model
  } catch { /* a stale workshop link should not block the studio */ }
}

function makeRound(prompt: string, refUrl = ''): CanvasRound {
  const index = rounds.value.length
  return {
    id: id(), prompt, model: newModel.value, n: newCount.value, size: newSize.value,
    quality: newQuality.value, refUrl, images: [], status: 'running', error: '',
    parentId: refUrl ? referenceSourceId.value : '',
    x: 30 + (index % 2) * 386, y: 24 + Math.floor(index / 2) * 384,
  }
}

async function runRound(round: CanvasRound): Promise<void> {
  const operation: CreativeOperation = round.refUrl ? 'image.edit' : 'image.generate'
  const callable = await ensureCreativeCatalog(operation)
  if (!callable.some((item) => item.model === round.model)) {
    round.status = 'error'
    round.error = callable.length
      ? '该节点使用的模型当前不支持此操作，请更换模型后重新生成。'
      : creativeCatalogEmptyMessage(operation)
    toastError(round.error)
    return
  }
  const modelCapabilities = normalizeModelCapabilities(callable.find((item) => item.model === round.model)?.capabilities)
  if (!modelCapabilities.size_options.some((option) => option.value === (round.size || '')) || round.n > modelCapabilities.max_n) {
    round.status = 'error'
    round.error = '该节点使用的尺寸或张数超出当前模型能力，请新建节点后再试。'
    toastError(round.error)
    return
  }
  round.status = 'running'
  round.error = ''
  await nextTick()
  try {
    const result = round.refUrl
      ? await workshopApi.editByUrl({ prompt: round.prompt, model: round.model, n: round.n, size: round.size || null, quality: round.quality, image_url: round.refUrl })
      : await workshopApi.generate({ prompt: round.prompt, model: round.model, n: round.n, size: round.size || null, quality: round.quality })
    round.images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!round.images.length) {
      round.status = 'error'
      round.error = result.message || '生成完成，但没有返回图片'
    } else {
      round.status = 'done'
      toastSuccess(`已生成 ${round.images.length} 张图片`)
    }
  } catch (err) {
    round.status = 'error'
    round.error = errorMessage(err, '生成失败，请稍后重试')
    if (!isWorkshopTaskCancelled(err)) toastError(round.error)
  }
}

async function createRound(): Promise<void> {
  if (creating.value) return
  const prompt = newPrompt.value.trim()
  if (!prompt) { toastError('请先输入提示词'); return }
  if (!newModelAvailable.value) { toastError(imageModelsEmptyMessage.value || '当前没有可用图像模型'); return }
  if (!newSizeOptions.value.some((option) => option.value === newSize.value)) { toastError('当前尺寸不被所选模型支持，请重新选择尺寸'); return }
  if (!newCountOptions.value.includes(newCount.value)) { toastError('当前张数超过所选模型的支持上限，请重新选择张数'); return }
  creating.value = true
  const round = makeRound(prompt, referenceUrl.value)
  rounds.value.push(round)
  newPrompt.value = ''
  referenceUrl.value = ''
  referenceSourceId.value = ''
  try { await runRound(round) } finally { creating.value = false; saveState() }
}

function removeRound(idValue: string): void {
  rounds.value = rounds.value.filter((r) => r.id !== idValue)
  saveState()
}
function addNote(): void {
  const el = canvasEl.value
  const x = el ? Math.round((el.scrollLeft + el.clientWidth / 2) / zoom.value - 110) : 30
  const y = el ? Math.round((el.scrollTop + el.clientHeight / 2) / zoom.value - 70) : 24
  notes.value.push({ id: id(), text: '', x: Math.max(2, x), y: Math.max(2, y) })
  saveState()
}
function removeNote(noteId: string): void {
  notes.value = notes.value.filter((note) => note.id !== noteId)
  saveState()
}
function startNoteDrag(event: PointerEvent, note: CanvasNote): void {
  if (event.button !== 0) return
  const target = event.target as HTMLElement | null
  if (target?.closest('button, textarea, input')) return
  noteDrag = { id: note.id, sx: event.clientX, sy: event.clientY, ox: note.x, oy: note.y }
  window.addEventListener('pointermove', onNoteDrag)
  window.addEventListener('pointerup', endNoteDrag, { once: true })
}
function onNoteDrag(event: PointerEvent): void {
  if (!noteDrag) return
  const note = notes.value.find((item) => item.id === noteDrag?.id)
  if (!note) return
  note.x = Math.max(2, noteDrag.ox + (event.clientX - noteDrag.sx) / zoom.value)
  note.y = Math.max(2, noteDrag.oy + (event.clientY - noteDrag.sy) / zoom.value)
}
function endNoteDrag(): void {
  window.removeEventListener('pointermove', onNoteDrag)
  noteDrag = null
  saveState()
}
function unlinkParent(round: CanvasRound): void {
  if (!round.parentId) return
  round.parentId = ''
  saveState()
  toastSuccess('已断开该节点的上游来源')
}

function newCanvas(): void {
  if ((rounds.value.length || chat.value.length || notes.value.length) && !window.confirm('新画布会清空当前节点和助手对话，继续吗？')) return
  rounds.value = []
  chat.value = []
  notes.value = []
  newPrompt.value = ''
  referenceUrl.value = ''
  referenceSourceId.value = ''
  assistantText.value = ''
  assistantError.value = ''
  saveState()
}

function setZoom(value: number): void {
  zoom.value = Math.min(2, Math.max(0.5, Math.round(value * 100) / 100))
}

function resetView(): void {
  setZoom(1)
  if (canvasEl.value) canvasEl.value.scrollTo({ left: 0, top: 0, behavior: 'smooth' })
}

function initHistory(): void {
  undoStack.value = [historySnapshot()]
  redoStack.value = []
}
function historySnapshot(): string {
  return JSON.stringify({ rounds: rounds.value, notes: notes.value })
}
function restoreHistorySnapshot(snapshot: string): void {
  const parsed = JSON.parse(snapshot) as CanvasRound[] | { rounds?: CanvasRound[]; notes?: CanvasNote[] }
  if (Array.isArray(parsed)) { rounds.value = parsed; return }
  rounds.value = Array.isArray(parsed.rounds) ? parsed.rounds : []
  notes.value = Array.isArray(parsed.notes) ? parsed.notes : []
}

function scheduleHistory(): void {
  if (historyGuard) return
  if (historyTimer !== null) window.clearTimeout(historyTimer)
  historyTimer = window.setTimeout(() => {
    historyTimer = null
    const snapshot = historySnapshot()
    if (snapshot === undoStack.value[undoStack.value.length - 1]) return
    undoStack.value = [...undoStack.value, snapshot].slice(-50)
    redoStack.value = []
  }, 350)
}

async function undo(): Promise<void> {
  if (!canUndo.value) return
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  const current = historySnapshot()
  if (current !== undoStack.value[undoStack.value.length - 1]) undoStack.value = [...undoStack.value, current]
  const previous = undoStack.value[undoStack.value.length - 2]
  undoStack.value = undoStack.value.slice(0, -1)
  redoStack.value = [...redoStack.value, current]
  historyGuard = true
  restoreHistorySnapshot(previous)
  saveState()
  await nextTick()
  historyGuard = false
}

async function redo(): Promise<void> {
  if (!canRedo.value) return
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  const next = redoStack.value[redoStack.value.length - 1]
  redoStack.value = redoStack.value.slice(0, -1)
  undoStack.value = [...undoStack.value, next]
  historyGuard = true
  restoreHistorySnapshot(next)
  saveState()
  await nextTick()
  historyGuard = false
}

function onHistoryKey(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
  const key = event.key.toLowerCase()
  if (key === 'escape') {
    if (selectedIds.value.length) selectedIds.value = []
    return
  }
  if ((key === 'delete' || key === 'backspace') && selectedIds.value.length) {
    event.preventDefault()
    removeSelected()
    return
  }
  if (!(event.ctrlKey || event.metaKey) || event.altKey) return
  if (key === 'z') {
    event.preventDefault()
    if (event.shiftKey) void redo()
    else void undo()
  } else if (key === 'y') {
    event.preventDefault()
    void redo()
  } else if (key === 'c' && selectedIds.value.length) {
    event.preventDefault()
    copySelected()
  } else if (key === 'v' && clipboardCount.value) {
    event.preventDefault()
    pasteCopied()
  } else if (key === 'a' && rounds.value.length) {
    event.preventDefault()
    toggleSelectAll()
  }
}

function onWheel(event: WheelEvent): void {
  if (!event.ctrlKey && !event.metaKey) return
  event.preventDefault()
  setZoom(zoom.value + (event.deltaY < 0 ? 0.25 : -0.25))
}

function exportCanvas(): void {
  const payload = {
    format: 'qingmeng-workshop-canvas',
    version: 1,
    exportedAt: new Date().toISOString(),
    rounds: rounds.value,
    chat: chat.value.slice(-24),
    notes: notes.value,
  }
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = `qingmeng-canvas-${new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19)}.json`
  link.click()
  URL.revokeObjectURL(url)
}

async function importCanvas(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const parsed = JSON.parse(await file.text())
    const rawRounds = Array.isArray(parsed) ? parsed : (Array.isArray(parsed?.rounds) ? parsed.rounds : null)
    if (!rawRounds) throw new Error('缺少 rounds 数组')
    if ((rounds.value.length || chat.value.length || notes.value.length) && !window.confirm('导入会替换当前画布节点和助手对话，继续吗？')) return
    rounds.value = rawRounds
      .filter((r: Partial<CanvasRound>) => r && typeof r.prompt === 'string')
      .slice(0, 60)
      .map((r: Partial<CanvasRound>) => ({
        id: typeof r.id === 'string' && r.id ? r.id : id(),
        prompt: String(r.prompt || ''),
        model: String(r.model || 'gpt-image-2'),
        n: Number(r.n) || 1,
        size: String(r.size || ''),
        quality: String(r.quality || 'auto'),
        refUrl: String(r.refUrl || ''),
        images: Array.isArray(r.images) ? r.images.filter((x: unknown) => typeof x === 'string') : [],
        status: r.status === 'running' ? 'error' : (r.status === 'done' || r.status === 'error' ? r.status : 'error'),
        error: r.status === 'running' ? '导入时这个节点正在生成，请点重试' : String(r.error || ''),
        x: Number(r.x) || 30,
        y: Number(r.y) || 30,
        parentId: typeof r.parentId === 'string' ? r.parentId : '',
      }))
    const rawChat = Array.isArray(parsed?.chat) ? parsed.chat : []
    chat.value = rawChat
      .filter((m: ChatItem) => m && (m.role === 'user' || m.role === 'assistant'))
      .slice(-24)
      .map((m: ChatItem) => ({ id: typeof m.id === 'string' ? m.id : id(), role: m.role, content: String(m.content || ''), prompt: String(m.prompt || '') }))
    const rawNotes = Array.isArray(parsed?.notes) ? parsed.notes : []
    notes.value = rawNotes
      .filter((n: Partial<CanvasNote>) => n && typeof n.text === 'string')
      .slice(0, 60)
      .map((n: Partial<CanvasNote>) => ({ id: typeof n.id === 'string' && n.id ? n.id : id(), text: String(n.text || '').slice(0, 2000), x: Number(n.x) || 30, y: Number(n.y) || 30 }))
    newPrompt.value = ''
    referenceUrl.value = ''
    referenceSourceId.value = ''
    assistantError.value = ''
    saveState()
    toastSuccess(`已导入 ${rounds.value.length} 个节点`)
  } catch (err) {
    toastError(errorMessage(err, '画布文件无法解析'))
  }
}

function absoluteUrl(url: string): string {
  try { return new URL(url, window.location.origin).href } catch { return url }
}

function arrangeLayout(): void {
  if (!rounds.value.length) return
  const ordered = [...rounds.value].sort((a, b) => (a.y - b.y) || (a.x - b.x))
  ordered.forEach((round, index) => {
    round.x = 30 + (index % 3) * 386
    round.y = 24 + Math.floor(index / 3) * 384
  })
  saveState()
  toastSuccess(`已整理 ${ordered.length} 个节点布局（可撤销）`)
}

function roundCoordinate(value: number): number {
  return Math.round(value * 100) / 100
}

function commitHistoryNow(): void {
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  const snapshot = historySnapshot()
  if (snapshot === undoStack.value[undoStack.value.length - 1]) return
  undoStack.value = [...undoStack.value, snapshot].slice(-50)
  redoStack.value = []
}

function measureSelectedBoxes(): CanvasBox[] {
  const nodes = Array.from(document.querySelectorAll<HTMLElement>('.up-canvasnode'))
  const boxes: CanvasBox[] = []
  rounds.value.forEach((round, index) => {
    if (!selectedIds.value.includes(round.id)) return
    const x = Number(round.x)
    const y = Number(round.y)
    if (!Number.isFinite(x) || !Number.isFinite(y)) return
    const el = nodes[index]
    const w = Number(el?.offsetWidth) || NODE_FALLBACK_WIDTH
    const h = Number(el?.offsetHeight) || NODE_FALLBACK_HEIGHT
    boxes.push({ round, x, y, w, h })
  })
  return boxes
}

function finishGeometryEdit(label: string, count: number, changed: boolean): void {
  saveState()
  if (changed) commitHistoryNow()
  toastSuccess(changed ? `已${label} ${count} 个节点（可撤销）` : `${count} 个节点已${label}`)
}

const ALIGN_LABELS: Record<AlignMode, string> = {
  left: '左对齐', hcenter: '水平居中', right: '右对齐',
  top: '顶对齐', vcenter: '垂直居中', bottom: '底对齐',
}

function alignSelected(mode: AlignMode): void {
  const boxes = measureSelectedBoxes()
  if (boxes.length < 2) return
  const left = Math.min(...boxes.map((box) => box.x))
  const right = Math.max(...boxes.map((box) => box.x + box.w))
  const top = Math.min(...boxes.map((box) => box.y))
  const bottom = Math.max(...boxes.map((box) => box.y + box.h))
  let changed = false
  for (const box of boxes) {
    if (mode === 'left' || mode === 'hcenter' || mode === 'right') {
      const target = mode === 'left' ? left : mode === 'hcenter' ? (left + right - box.w) / 2 : right - box.w
      const next = Math.max(2, roundCoordinate(target))
      if (next !== box.round.x) { box.round.x = next; changed = true }
    } else {
      const target = mode === 'top' ? top : mode === 'vcenter' ? (top + bottom - box.h) / 2 : bottom - box.h
      const next = Math.max(2, roundCoordinate(target))
      if (next !== box.round.y) { box.round.y = next; changed = true }
    }
  }
  finishGeometryEdit(ALIGN_LABELS[mode], boxes.length, changed)
}

function distributeSelected(axis: 'x' | 'y'): void {
  const boxes = measureSelectedBoxes()
  if (boxes.length < 3) return
  const sizeOf = (box: CanvasBox): number => (axis === 'x' ? box.w : box.h)
  const startOf = (box: CanvasBox): number => (axis === 'x' ? box.x : box.y)
  const ordered = [...boxes].sort((a, b) => (startOf(a) + sizeOf(a) / 2) - (startOf(b) + sizeOf(b) / 2))
  const start = Math.min(...ordered.map(startOf))
  const end = Math.max(...ordered.map((box) => startOf(box) + sizeOf(box)))
  const total = ordered.reduce((sum, box) => sum + sizeOf(box), 0)
  const gap = (end - start - total) / (ordered.length - 1)
  const shift = Math.max(0, 2 - start)
  let cursor = start + shift
  let changed = false
  for (const box of ordered) {
    const next = roundCoordinate(cursor)
    if (axis === 'x') {
      if (next !== box.round.x) { box.round.x = next; changed = true }
    } else if (next !== box.round.y) {
      box.round.y = next
      changed = true
    }
    cursor += sizeOf(box) + gap
  }
  finishGeometryEdit(`${axis === 'x' ? '水平' : '垂直'}等距分布`, ordered.length, changed)
}

function toggleLibrary(): void {
  showLibrary.value = !showLibrary.value
  if (showLibrary.value) libraryItems.value = listGenBoxLibrary()
}
function useLibraryReference(item: GenBoxLibraryItem): void {
  referenceUrl.value = absoluteUrl(item.url)
  referenceSourceId.value = ''
  newPrompt.value = ''
  showLibrary.value = false
  toastSuccess('已从素材库设为参考图')
  void nextTick(() => document.getElementById('studio-prompt')?.focus())
}
function useLibraryPrompt(item: GenBoxLibraryItem): void {
  newPrompt.value = item.prompt || ''
  showLibrary.value = false
  toastSuccess('已从素材库填入提示词')
  void nextTick(() => document.getElementById('studio-prompt')?.focus())
}
function saveImageToLibrary(round: CanvasRound, url: string): void {
  const result = addGenBoxLibrary({ url, prompt: round.prompt, model: round.model, source: 'canvas' })
  toastSuccess(result === 'added' ? '已存入 图像工坊 · 媒体库（来源：无限画布）' : '这张图已在媒体库中')
}

function clearReference(): void {
  referenceUrl.value = ''
  referenceSourceId.value = ''
}

function toggleSelected(idValue: string): void {
  selectedIds.value = selectedIds.value.includes(idValue)
    ? selectedIds.value.filter((id) => id !== idValue)
    : [...selectedIds.value, idValue]
}
function setHoveredNode(idValue: string): void {
  hoveredNodeId.value = idValue
}
function clearHoveredNode(idValue: string): void {
  if (hoveredNodeId.value === idValue) hoveredNodeId.value = ''
}
function onNodeClick(event: MouseEvent, round: CanvasRound): void {
  if (!(event.ctrlKey || event.metaKey || event.shiftKey)) return
  const target = event.target as HTMLElement | null
  if (target?.closest('button, a, input, textarea, select')) return
  toggleSelected(round.id)
}
function toggleSelectAll(): void {
  selectedIds.value = allSelected.value ? [] : rounds.value.map((round) => round.id)
}
function removeSelected(): void {
  if (!selectedIds.value.length) return
  if (!window.confirm(`删除选中的 ${selectedIds.value.length} 个节点吗？`)) return
  const ids = new Set(selectedIds.value)
  rounds.value = rounds.value.filter((round) => !ids.has(round.id))
  selectedIds.value = []
  saveState()
}
function retrySelected(): void {
  const targets = rounds.value.filter((round) => selectedIds.value.includes(round.id) && round.status !== 'running')
  if (!targets.length) { toastError('选中的节点正在生成或不存在'); return }
  if (!window.confirm(`将重新生成选中的 ${targets.length} 个节点，并会调用当前账号钱包，继续吗？`)) return
  toastSuccess(`已开始重新生成 ${targets.length} 个节点`)
  void Promise.all(targets.map((round) => runRound(round))).finally(() => saveState())
}
function copySelected(): void {
  const chosen = rounds.value.filter((round) => selectedIds.value.includes(round.id))
  if (!chosen.length) return
  clipboardText.value = JSON.stringify(chosen)
  toastSuccess(`已复制 ${chosen.length} 个节点，点「粘贴」生成副本`)
}
function pasteCopied(): void {
  let source: CanvasRound[] = []
  try {
    const parsed = JSON.parse(clipboardText.value || '[]')
    if (Array.isArray(parsed)) source = parsed as CanvasRound[]
  } catch { /* invalid clipboard */ }
  if (!source.length) return
  const idMap = new Map<string, string>()
  source.forEach((round) => idMap.set(round.id, id()))
  const clones = source.map((round, index): CanvasRound => ({
    ...round,
    id: idMap.get(round.id) as string,
    x: (Number(round.x) || 30) + 36 + index * 22,
    y: (Number(round.y) || 24) + 36 + index * 22,
    images: Array.isArray(round.images) ? [...round.images] : [],
    parentId: round.parentId && idMap.has(round.parentId) ? idMap.get(round.parentId) : round.parentId,
    status: round.status === 'running' ? 'error' : round.status,
    error: round.status === 'running' ? '复制时该节点正在生成，已标记失败，请重试' : round.error,
  }))
  rounds.value.push(...clones)
  selectedIds.value = clones.map((clone) => clone.id)
  saveState()
  toastSuccess(`已粘贴 ${clones.length} 个节点副本`)
}

async function useAsReference(url: string, sourceRoundId = ''): Promise<void> {
  referenceUrl.value = absoluteUrl(url)
  referenceSourceId.value = sourceRoundId
  newPrompt.value = ''
  toastSuccess('已设为参考图，填好修改要求后生成新节点')
  await nextTick()
  document.getElementById('studio-composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  document.getElementById('studio-prompt')?.focus()
}

function startDrag(event: PointerEvent, round: CanvasRound): void {
  if (event.button !== 0 || (event.target as HTMLElement).closest('button, a')) return
  drag = { id: round.id, sx: event.clientX, sy: event.clientY, ox: round.x, oy: round.y }
  draggedId.value = round.id
  window.addEventListener('pointermove', onDrag)
  window.addEventListener('pointerup', endDrag, { once: true })
}
function onDrag(event: PointerEvent): void {
  if (!drag) return
  const round = rounds.value.find((r) => r.id === drag?.id)
  if (!round) return
  round.x = Math.max(2, drag.ox + (event.clientX - drag.sx) / zoom.value)
  round.y = Math.max(2, drag.oy + (event.clientY - drag.sy) / zoom.value)
}
function endDrag(): void {
  window.removeEventListener('pointermove', onDrag)
  drag = null
  draggedId.value = ''
  saveState()
}

function startPan(event: PointerEvent): void {
  if (event.button !== 0) return
  const target = event.target as HTMLElement | null
  if (target?.closest('.up-canvasnode, button, a, input, textarea, select')) return
  if (event.shiftKey) { startBoxSelect(event); return }
  const el = canvasEl.value
  if (!el) return
  pan = { sx: event.clientX, sy: event.clientY, sl: el.scrollLeft, st: el.scrollTop }
  window.addEventListener('pointermove', onPan)
  window.addEventListener('pointerup', endPan, { once: true })
}
function onPan(event: PointerEvent): void {
  if (!pan || !canvasEl.value) return
  canvasEl.value.scrollLeft = pan.sl - (event.clientX - pan.sx)
  canvasEl.value.scrollTop = pan.st - (event.clientY - pan.sy)
}
function endPan(): void {
  window.removeEventListener('pointermove', onPan)
  pan = null
}
function boxPoint(event: PointerEvent): { x: number; y: number } | null {
  const el = canvasEl.value
  if (!el) return null
  const rect = el.getBoundingClientRect()
  return {
    x: (event.clientX - rect.left + el.scrollLeft) / zoom.value,
    y: (event.clientY - rect.top + el.scrollTop) / zoom.value,
  }
}
function startBoxSelect(event: PointerEvent): void {
  const point = boxPoint(event)
  if (!point) return
  event.preventDefault()
  boxStart = point
  selectionBox.value = { x1: point.x, y1: point.y, x2: point.x, y2: point.y }
  window.addEventListener('pointermove', onBoxSelectMove)
  window.addEventListener('pointerup', endBoxSelect, { once: true })
}
function onBoxSelectMove(event: PointerEvent): void {
  if (!boxStart) return
  const point = boxPoint(event)
  if (!point) return
  selectionBox.value = { x1: boxStart.x, y1: boxStart.y, x2: point.x, y2: point.y }
}
function endBoxSelect(): void {
  window.removeEventListener('pointermove', onBoxSelectMove)
  const box = selectionBox.value
  boxStart = null
  selectionBox.value = null
  if (!box || Math.abs(box.x2 - box.x1) < 4 || Math.abs(box.y2 - box.y1) < 4) return
  const x1 = Math.min(box.x1, box.x2)
  const y1 = Math.min(box.y1, box.y2)
  const x2 = Math.max(box.x1, box.x2)
  const y2 = Math.max(box.y1, box.y2)
  const nodes = Array.from(document.querySelectorAll('.up-canvasnode')) as HTMLElement[]
  const hits = rounds.value.filter((round, index) => {
    const node = nodes[index]
    if (!node) return false
    const width = node.offsetWidth || 354
    const height = node.offsetHeight || 160
    return round.x < x2 && round.x + width > x1 && round.y < y2 && round.y + height > y1
  }).map((round) => round.id)
  selectedIds.value = hits
  if (hits.length) toastSuccess(`已框选 ${hits.length} 个节点`)
}

function prepareAssistant(prompt: string): void {
  assistantText.value = `请帮我优化这段画布提示词，让它更适合图像模型生成：\n${prompt}`
  assistantError.value = ''
  document.getElementById('studio-assistant')?.focus()
  document.querySelector('.up-assistant')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function applyAssistantPrompt(prompt: string): void {
  newPrompt.value = prompt
  assistantError.value = ''
  toastSuccess('已带入画布，确认模型后点「生成新节点」')
  document.getElementById('studio-composer')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  document.getElementById('studio-prompt')?.focus()
}

async function generateFromAssistant(prompt: string): Promise<void> {
  if (creating.value) return
  newPrompt.value = prompt
  await createRound()
}

async function askAssistant(): Promise<void> {
  const message = assistantText.value.trim()
  if (!message || assistantBusy.value) return
  if (!chatModelAvailable.value) {
    assistantError.value = chatModelsEmptyMessage.value || '当前没有可用文本模型，请稍后重试'
    return
  }
  const history = chat.value.slice(-8).map((m) => ({
    role: m.role,
    content: m.role === 'assistant' && m.prompt
      ? `${m.content}\n\n【上一轮提示词】\n${m.prompt}`
      : m.content,
  }))
  const userItem: ChatItem = { id: id(), role: 'user', content: message, prompt: '' }
  chat.value.push(userItem)
  assistantText.value = ''
  assistantError.value = ''
  assistantBusy.value = true
  saveState()
  try {
    const result = await workshopApi.assistant({ message, model: chatModel.value, history })
    chat.value.push({ id: id(), role: 'assistant', content: result.reply || '已整理完成。', prompt: result.prompt || '' })
    if (!result.prompt) assistantError.value = '助手这次没有给出可用的绘画提示词，可以再让它「整理成一段提示词」。'
  } catch (err) {
    chat.value = chat.value.filter((m) => m.id !== userItem.id)
    assistantText.value = message
    assistantError.value = errorMessage(err, '创意助手暂时不可用，请稍后重试')
  } finally {
    assistantBusy.value = false
    saveState()
  }
}

function clearChat(): void {
  if (chat.value.length && !window.confirm('清空与创意助手的对话吗？')) return
  chat.value = []
  assistantError.value = ''
  saveState()
}

watch([rounds, chat, notes], saveState, { deep: true })
watch(rounds, scheduleHistory, { deep: true })
watch(notes, scheduleHistory, { deep: true })
watch(rounds, () => {
  const ids = new Set(rounds.value.map((round) => round.id))
  if (selectedIds.value.some((id) => !ids.has(id))) selectedIds.value = selectedIds.value.filter((id) => ids.has(id))
  if (hoveredNodeId.value && !ids.has(hoveredNodeId.value)) hoveredNodeId.value = ''
}, { deep: true })
watch([zoom, rounds], () => { void nextTick(syncViewport) }, { deep: true })
onMounted(async () => {
  restoreState()
  restoreProjects()
  initHistory()
  window.addEventListener('keydown', onHistoryKey)
  stopLibrarySubscription = subscribeGenBoxLibrary(() => {
    if (showLibrary.value) libraryItems.value = listGenBoxLibrary()
  })
  libraryItems.value = listGenBoxLibrary()
  void canvasCloud.start()
  await Promise.all([ensureImageModels(), ensureChatModels()])
  await loadFromQuery()
  try {
    const prefill = sessionStorage.getItem('qm_canvas_prefill')
    if (prefill) {
      newPrompt.value = prefill
      sessionStorage.removeItem('qm_canvas_prefill')
      toastSuccess('已从提示词画廊带入画布输入框')
    }
  } catch { /* noop */ }
  await nextTick()
  syncViewport()
  if (newPrompt.value) document.getElementById('studio-prompt')?.focus()
})
onBeforeUnmount(() => {
  cancelWorkshopTaskPolls()
  window.removeEventListener('pointermove', onDrag)
  window.removeEventListener('pointerup', endDrag)
  window.removeEventListener('pointermove', onPan)
  window.removeEventListener('pointerup', endPan)
  window.removeEventListener('pointermove', onBoxSelectMove)
  window.removeEventListener('pointerup', endBoxSelect)
  window.removeEventListener('pointermove', onNoteDrag)
  window.removeEventListener('pointerup', endNoteDrag)
  window.removeEventListener('keydown', onHistoryKey)
  stopLibrarySubscription?.()
  stopLibrarySubscription = null
  if (historyTimer !== null) { window.clearTimeout(historyTimer); historyTimer = null }
  saveState()
})
</script>

<style scoped>
.up-studio__groupselect { max-width: 420px; margin-bottom: 12px; }
.up-canvasprojects { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 10px; }
.up-canvasprojects__select { max-width: 280px; }
.up-studio__grid { display: grid; grid-template-columns: minmax(0, 1fr) 330px; gap: 16px; align-items: start; }
.up-studio__canvascol { min-width: 0; }
.up-studio__composer { padding: 18px; display: flex; flex-direction: column; gap: 10px; }
.up-studio__prompt { resize: vertical; }
.up-studio__modelfield { gap: 5px; }
.up-studio__advanced summary { cursor: pointer; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-studio__advgrid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin-top: 8px; }
.up-studio__advgrid label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-studio__composerfoot { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.up-studiorref { display: flex; align-items: center; gap: 10px; padding: 8px; border: 1px solid hsl(var(--border)); border-radius: 9px; }
.up-studiorref img { width: 54px; height: 54px; object-fit: cover; border-radius: 7px; }
.up-studiorref div { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-studiorref strong { color: hsl(var(--foreground)); }
.up-studio__empty { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 44px 20px; color: hsl(var(--muted-foreground)); text-align: center; border: 1px dashed hsl(var(--border)); border-radius: 12px; margin-top: 14px; }
.up-studio__empty strong { color: hsl(var(--foreground)); }
.up-studio__canvastools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 14px; }
.up-studio__toolspacer { flex: 1 1 auto; }
.up-studio__file { display: none; }
.up-canvaslibrary { margin-top: 10px; border: 1px solid hsl(var(--border)); border-radius: 10px; padding: 11px; background: hsl(var(--card)); display: flex; flex-direction: column; gap: 8px; }
.up-canvaslibrary__head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.up-canvaslibrary__head > div:first-child { display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap; }
.up-canvaslibrary__headactions { display: flex; align-items: center; gap: 8px; }
.up-canvaslibrary__grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.up-canvaslibrary__item { border: 1px solid hsl(var(--border)); border-radius: 8px; padding: 6px; display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.up-canvaslibrary__item img { width: 100%; height: 110px; object-fit: cover; border-radius: 5px; background: hsl(var(--muted)); display: block; }
.up-canvaslibrary__item p { margin: 0; font-size: 11px; color: hsl(var(--muted-foreground)); overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
.up-canvaslibrary__item > div { display: flex; gap: 7px; flex-wrap: wrap; }
.up-minimaprow { display: flex; align-items: flex-end; gap: 8px; margin-top: 8px; }
.up-studiominimap { position: relative; flex: none; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--card)); overflow: hidden; cursor: pointer; }
.up-studiominimap__node { position: absolute; min-width: 24px; min-height: 24px; border: 0; border-radius: 2px; padding: 0; background: hsl(var(--primary) / .38); cursor: pointer; }
.up-studiominimap__node:hover { background: hsl(var(--primary)); }
.up-studiominimap__viewport { position: absolute; border: 1.5px solid hsl(var(--primary)); border-radius: 2px; background: hsl(var(--primary) / .12); pointer-events: none; box-sizing: border-box; }
.up-studiocanvas { position: relative; margin-top: 14px; border: 1px solid hsl(var(--border)); border-radius: 12px; overflow: auto; background-color: hsl(var(--muted) / 0.35); background-image: radial-gradient(hsl(var(--border)) 1px, transparent 1px); background-size: 22px 22px; }
.up-studiocanvas { cursor: grab; }
.up-studiocanvas:active { cursor: grabbing; }
.up-studiocanvas__inner { position: relative; transform-origin: top left; }
.up-studioedges { position: absolute; inset: 0; pointer-events: none; z-index: 0; color: hsl(var(--primary)); overflow: visible; }
.up-studioedges line { stroke: currentColor; stroke-width: 2; vector-effect: non-scaling-stroke; opacity: .55; }
.up-studioedges line { transition: opacity .15s ease, stroke-width .15s ease; }
.up-studioedges line.is-lineage { opacity: 1; stroke-width: 2.6; }
.up-studioedges line.is-dimmed { opacity: .14; }
.up-studio__aligntools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 8px; padding: 8px 10px; border: 1px dashed hsl(var(--border)); border-radius: 9px; background: hsl(var(--muted) / .35); }
.up-studioselection { position: absolute; z-index: 2; pointer-events: none; border: 1px dashed hsl(var(--primary)); background: hsl(var(--primary) / .12); border-radius: 3px; }
.up-canvasnote { position: absolute; z-index: 1; width: 220px; border: 1px solid #fcd34d; border-radius: 8px; background: #fef3c7; color: #422006; padding: 8px; box-shadow: 0 4px 15px rgb(120 80 0 / .12); cursor: grab; touch-action: none; }
.up-canvasnote:active { cursor: grabbing; }
.up-canvasnote__handle { display: block; font-size: 10px; color: #92400e; margin-bottom: 4px; user-select: none; }
.up-canvasnote__del { position: absolute; right: 2px; top: 1px; display: inline-flex; align-items: center; justify-content: center; min-width: 24px; min-height: 24px; width: 24px; height: 24px; border: 0; background: transparent; color: #92400e; cursor: pointer; font-size: 16px; line-height: 1; padding: 0; }
.up-canvasnote__text { width: 100%; min-height: 64px; border: 0; resize: vertical; background: transparent; color: inherit; font: inherit; font-size: 12px; line-height: 1.55; outline: none; padding: 0 26px 0 0; box-sizing: border-box; }
.up-studiocanvas.is-bg-grid { background-image: linear-gradient(hsl(var(--border)) 1px, transparent 1px), linear-gradient(90deg, hsl(var(--border)) 1px, transparent 1px); background-size: 24px 24px; }
.up-studiocanvas.is-bg-plain { background-image: none; }
.up-canvasnode { position: absolute; z-index: 1; width: 354px; border: 1px solid hsl(var(--border)); border-radius: 11px; background: hsl(var(--card)); box-shadow: 0 5px 18px hsl(var(--foreground) / 0.06); padding: 11px; display: flex; flex-direction: column; gap: 8px; }
.up-canvasnode.is-running { border-color: hsl(var(--primary) / 0.5); }
.up-canvasnode.is-error { border-color: hsl(var(--tone-warning-strong, 35 90% 45%) / 0.5); }
.up-canvasnode__head { display: flex; justify-content: space-between; align-items: center; cursor: grab; user-select: none; touch-action: none; }
.up-canvasnode__head:active { cursor: grabbing; }
.up-canvasnode__headleft { display: flex; align-items: center; gap: 6px; }
.up-canvasnode__lineage { border-radius: 999px; background: hsl(var(--primary) / .12); color: hsl(var(--primary)); font-size: 10px; line-height: 1; padding: 2px 5px; white-space: nowrap; }
.up-canvasnode__select { width: 24px; height: 24px; min-width: 24px; min-height: 24px; border: 1px solid hsl(var(--border)); border-radius: 4px; background: transparent; color: hsl(var(--primary-foreground)); display: inline-flex; align-items: center; justify-content: center; cursor: pointer; padding: 0; }
.up-canvasnode.is-selected { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.up-canvasnode.is-selected .up-canvasnode__select { background: hsl(var(--primary)); border-color: hsl(var(--primary)); }
.up-canvasnode.is-hovered { border-color: hsl(var(--primary) / .65); }
.up-canvasnode.is-lineage { box-shadow: 0 0 0 2px hsl(var(--primary) / .55), 0 5px 18px hsl(var(--foreground) / .06); }
.up-canvasnode__del { display: inline-flex; align-items: center; justify-content: center; min-width: 24px; min-height: 24px; border: 0; background: transparent; color: hsl(var(--muted-foreground)); cursor: pointer; padding: 2px; }
.up-canvasnode__prompt { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font-size: 13px; line-height: 1.6; max-height: 158px; overflow: auto; }
.up-canvasnode__meta { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; }
.up-canvasnode__linkmeta { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.up-canvasnode__ref { position: relative; width: 92px; height: 92px; flex: none; }
.up-canvasnode__ref img { width: 100%; height: 100%; object-fit: cover; border-radius: 7px; display: block; }
.up-canvasnode__ref span { position: absolute; left: 5px; bottom: 5px; border-radius: 4px; background: hsl(var(--background) / 0.85); color: hsl(var(--foreground)); padding: 1px 5px; font-size: 10px; }
.up-canvasnode__wait { display: flex; align-items: center; gap: 8px; color: hsl(var(--primary)); font-size: 12px; padding: 18px 0; }
.up-canvasnode__images { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 5px; }
.up-canvasnode__images.is-multi { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.up-canvasnode__images figure { margin: 0; min-width: 0; }
.up-canvasnode__images img { width: 100%; aspect-ratio: 1 / 1; object-fit: cover; border-radius: 6px; display: block; background: hsl(var(--muted)); }
.up-canvasnode__images figcaption { display: flex; justify-content: space-between; align-items: center; gap: 4px; margin-top: 3px; font-size: 11px; }
.up-canvasnode__actions { display: flex; flex-wrap: wrap; gap: 5px; }
.up-assistant { padding: 16px; display: flex; flex-direction: column; gap: 9px; position: sticky; top: 12px; max-height: calc(100vh - 26px); overflow: auto; }
.up-assistant__model { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-assistant__log { display: flex; flex-direction: column; gap: 8px; }
.up-assistant__msg { border-radius: 8px; padding: 8px 10px; border: 1px solid hsl(var(--border)); }
.up-assistant__msg.is-user { background: hsl(var(--primary) / 0.06); }
.up-assistant__role { display: block; font-size: 10px; letter-spacing: .08em; text-transform: uppercase; color: hsl(var(--muted-foreground)); margin-bottom: 3px; }
.up-assistant__msg p { margin: 0; font-size: 12px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.up-assistant__prompt { margin: 6px 0 0; padding: 7px; border-radius: 6px; background: hsl(var(--muted) / 0.6); white-space: pre-wrap; overflow-wrap: anywhere; font-size: 11px; max-height: 160px; overflow: auto; }
.up-assistant__actions { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 7px; }
.up-assistant__form { display: flex; flex-direction: column; gap: 5px; border-top: 1px solid hsl(var(--border)); padding-top: 9px; }
.up-assistant__form label { font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-assistant__form .up-btn { align-self: flex-end; }
@media (max-width: 1100px) { .up-studio__grid { grid-template-columns: 1fr; } .up-assistant { position: static; max-height: none; } }
@media (max-width: 560px) { .up-studio__advgrid { grid-template-columns: 1fr; } .up-canvasnode { width: calc(100vw - 70px); } }
</style>
