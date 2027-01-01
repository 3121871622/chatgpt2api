<template>
  <div class="up-view up-klong">
    <ImageDropOverlay :visible="dropDragging" />
    <PageHead eyebrow="对话画师 · 智能体工作台" title="对话画师 · 智能体工作台">
      <template #actions>
        <RouterLink to="/klong/prompts" class="up-btn"><UiIcon name="image" :size="15" />提示词画廊</RouterLink>
        <RouterLink to="/workshop" class="up-btn"><UiIcon name="arrow-left" :size="15" />创意工坊</RouterLink>
      </template>
      对话式创作：说出想法，Agent 整理成完整提示词；只有你点击生成按钮后才会提交图像任务并计费，失败不会自动重试。想直接写提示词、管理参数并看结果网格，请切到「图片」页签；Agent 改写与图片生成的实际费用以调用账单为准。
    </PageHead>
    <KlongTabs active="agent" />
    <CreativeCloudStatus :status="klongCloudStatus" :message="klongCloudMessage" />

    <div class="up-klong__grid">
      <section class="up-card up-klong__chat">
        <div class="up-klong__chattop">
          <div><p class="up-kicker">AGENT CHAT · IMAGE</p><h2>对话绘画</h2></div>
          <div class="up-klong__chatactions">
            <button type="button" class="up-linkbtn" @click="exportChat">导出对话</button>
            <button type="button" class="up-linkbtn" @click="chatImportInput?.click()">导入对话</button>
            <button type="button" class="up-linkbtn" @click="showSessions = !showSessions">历史会话</button>
            <input ref="chatImportInput" class="up-klong__file" type="file" accept="application/json,.json" @change="importChat" />
            <button type="button" class="up-linkbtn" @click="clearChat">清空对话</button>
          </div>
        </div>
        <div v-if="showSessions" class="up-klong__sessions">
          <div class="up-klong__sessionshead"><strong>历史会话</strong><span class="up-field__hint">{{ sessions.length }} / 20 条已保存</span><button type="button" class="up-btn up-btn--sm" @click="saveSession">保存当前对话</button></div>
          <p v-if="!sessions.length" class="up-field__hint">还没有保存的历史会话：对话有内容后点「保存当前对话」，之后可载入/删除、按文件夹整理。</p>
          <template v-else>
            <div class="up-klong__sessiontools">
              <input v-model="sessionQuery" class="up-input up-klong__sessionsearch" type="search" maxlength="80" placeholder="搜索标题或对话内容" aria-label="搜索历史会话" autocomplete="off" />
              <button type="button" class="up-btn up-btn--sm" @click="createFolder">新建文件夹</button>
            </div>
            <div class="up-klong__folderchips" role="group" aria-label="按文件夹筛选历史会话">
              <button v-for="option in sessionFolderOptions" :key="option.value" type="button" class="up-klong__folderchip" :class="{ 'is-active': sessionFolderFilterResolved === option.value }" :aria-pressed="sessionFolderFilterResolved === option.value" @click="sessionFolderFilter = option.value"><span class="up-klong__folderchipname">{{ option.label }}</span><span class="up-klong__folderchipcount">{{ option.count }}</span></button>
            </div>
            <p v-if="!sessionFolders.length" class="up-field__hint">还没有文件夹：点「新建文件夹」把历史会话分组；删除文件夹不会删除会话。</p>
            <div v-else-if="activeSessionFolder" class="up-klong__folderactions">
              <span class="up-field__hint">当前文件夹：{{ activeSessionFolder.name }}</span>
              <button type="button" class="up-linkbtn" @click="renameFolder(activeSessionFolder.id)">重命名</button>
              <button type="button" class="up-linkbtn" @click="deleteFolder(activeSessionFolder.id)">删除文件夹</button>
            </div>
            <div class="up-klong__sessionmeta">
              <span class="up-field__hint" role="status" aria-live="polite">命中 {{ filteredSessions.length }} / {{ sessions.length }} 条</span>
              <button v-if="sessionQuery.trim() || sessionFolderFilterResolved !== 'all'" type="button" class="up-linkbtn" @click="clearSessionFilters">清除筛选</button>
            </div>
            <p v-if="sessionFolderMessage" class="up-klong__err" role="alert">{{ sessionFolderMessage }}</p>
            <p v-if="sessionFoldersWriteFailed" class="up-field__hint">本地存储不可用：文件夹只在本次打开期间有效，刷新后会丢失。</p>
            <p v-if="!filteredSessions.length" class="up-field__hint">{{ sessionEmptyHint }}</p>
            <article v-for="item in filteredSessions" :key="item.id" class="up-klong__sessionrow">
              <button type="button" class="up-linkbtn up-klong__sessionopen" @click="loadSession(item)"><strong>{{ item.title }}</strong><span>{{ item.messages.length }} 条 · {{ new Date(item.updatedAt).toLocaleString('zh-CN') }}</span></button>
              <select class="up-input up-klong__sessionmove" :value="sessionFolderValue(item)" :aria-label="`「${item.title}」所在的文件夹`" @change="moveSessionFolder(item.id, $event)">
                <option value="">未分组</option>
                <option v-for="folder in sessionFolders" :key="folder.id" :value="folder.id">{{ folder.name }}</option>
              </select>
              <button type="button" class="up-linkbtn" @click="deleteSession(item.id)">删除</button>
            </article>
          </template>
        </div>
        <div v-if="!messages.length" class="up-klong__empty">
          <UiIcon name="sparkles" :size="30" />
          <strong>告诉 Agent 你想画什么</strong>
          <p>例如「雨夜霓虹街头的橘猫，电影感竖版」；也可以让它把上一轮画面改成另一种风格。</p>
          <div class="up-klong__ideas">
            <button v-for="idea in ideas" :key="idea" type="button" class="up-btn up-btn--sm" @click="draft = idea">{{ idea }}</button>
          </div>
        </div>
        <div v-else class="up-klong__log">
          <article v-for="message in messages" :key="message.id" class="up-klongmsg" :class="`is-${message.role}`">
            <span class="up-klongmsg__role">{{ message.role === 'user' ? '你' : '对话画师 Agent' }}</span>
            <p class="up-klongmsg__text">{{ message.content }}</p>
            <pre v-if="message.prompt" class="up-klongmsg__prompt">{{ message.prompt }}</pre>
            <div v-if="message.role === 'assistant' && message.prompt" class="up-klongmsg__actions">
              <button type="button" class="up-btn up-btn--sm up-btn--primary" :disabled="message.generating || !imageModelAvailable" :aria-busy="message.generating || undefined" @click="generate(message)">
                <UiIcon :name="message.generating ? 'loader' : 'image'" :size="14" />{{ generateButtonLabel(message) }}
              </button>
              <button type="button" class="up-btn up-btn--sm" :disabled="message.generating" @click="askChange(message)">让 Agent 修改</button>
              <button type="button" class="up-btn up-btn--sm" @click="copyPrompt(message.prompt)">复制提示词</button>
              <button type="button" class="up-btn up-btn--sm" :disabled="message.generating" @click="editPrompt(message)">编辑提示词</button>
            </div>
            <p v-if="message.role === 'assistant' && message.prompt" class="up-klongmsg__gate">只有点击生成按钮才会提交图像任务并计费；失败不会自动重试。</p>
            <div v-if="message.generating" class="up-klongmsg__wait" role="status" aria-live="polite">
              <UiIcon name="loader" :size="18" />
              <span>{{ generationProgressText(message) }}</span>
              <span v-if="message.generation?.taskId" class="up-mono up-klongmsg__taskid">任务 {{ message.generation.taskId }}</span>
              <span v-if="message.generation?.mode === 'edit'" class="up-field__hint">参考图编辑为同步请求，请保持页面打开。</span>
              <span v-else class="up-field__hint">离开页面不会取消任务，可在任务历史查看。</span>
            </div>
            <div v-if="message.generation" class="up-klongmsg__genmeta" role="group" aria-label="本次图像生成设置与计费说明">
              <div class="up-klongmsg__genmetaline">
                <span class="up-klongmsg__mode">{{ message.generation.mode === 'edit' ? '参考图编辑' : '文生图' }}</span>
                <span class="up-mono">{{ message.generation.modelLabel }}</span>
                <span>{{ message.generation.sizeLabel }}</span>
                <span>{{ message.generation.count }} 张</span>
                <span>质量 {{ message.generation.qualityLabel }}</span>
                <span v-if="message.generation.mode === 'edit' && message.generation.referenceName">参考图：{{ message.generation?.referenceName }}</span>
              </div>
              <p class="up-klongmsg__billing">{{ message.generation.billing }}</p>
              <div v-if="message.generation.taskId" class="up-klongmsg__genmetafoot">
                <span class="up-mono">任务 {{ message.generation.taskId }}</span>
                <RouterLink to="/tasks" class="up-link">任务历史</RouterLink>
              </div>
            </div>
            <div v-if="!message.generating && message.generation?.status === 'detached'" class="up-alert up-alert--info" role="status">
              <UiIcon name="alert" :size="15" />
              <div class="up-alert__body">
                <template v-if="message.generation?.taskId">已停止在这个页面等待；图像任务没有取消，仍可能在后台继续。可到 <RouterLink to="/tasks" class="up-link">任务历史</RouterLink> 查看结果。</template>
                <template v-else>页面刷新或离开后已停止等待；如果任务已提交，可在 <RouterLink to="/tasks" class="up-link">任务历史</RouterLink> 查看进展。</template>
                本页不会自动重试。
              </div>
            </div>
            <div v-if="message.error" class="up-alert up-alert--warning" role="alert">
              <UiIcon name="alert" :size="15" />
              <div class="up-alert__body">
                {{ message.error }}
                <span v-if="message.generation?.status === 'failed'" class="up-klongmsg__failhint">本次未自动重试；点击上方「重试生成」会按当前设置重新提交并计费。</span>
              </div>
            </div>
            <p v-if="!message.generating && message.generation?.status === 'failed' && message.images?.length" class="up-klongmsg__gate">下方是本次失败前已成功生成的结果。</p>
            <div v-if="!message.generating && message.images?.length" class="up-klongmsg__images">
              <figure v-for="(url, index) in message.images" :key="url">
                <img :src="url" :alt="`Agent 生成图片 ${index + 1}`" loading="lazy" />
                <figcaption>
                  <button type="button" class="up-linkbtn" @click="useResultAsReference(url)">作为参考图</button>
                  <button type="button" class="up-linkbtn" @click="continueInStudio(message, url)">去图片台继续编辑</button>
                  <button type="button" class="up-linkbtn" @click="saveResultToLibrary(message, url)">存媒体库</button>
                  <a :href="url" target="_blank" rel="noopener noreferrer" class="up-link">打开原图</a>
                  <a :href="url" :download="`klong-result-${index + 1}.png`" class="up-link">下载</a>
                </figcaption>
              </figure>
            </div>
          </article>
        </div>
        <div v-if="error" class="up-alert up-alert--warning" role="alert"><UiIcon name="alert" :size="15" /><div class="up-alert__body">{{ error }}</div></div>
        <form class="up-klong__form" @submit.prevent="send">
          <label for="klong-input">和 Agent 说你想画什么</label>
          <textarea id="klong-input" v-model="draft" class="up-textarea" rows="3" maxlength="4000" placeholder="描述想法，或说怎么修改上一张画面" @keydown.enter.exact.prevent="send"></textarea>
          <div class="up-klong__sendrow">
            <span class="up-field__hint">Enter 发送 · Shift+Enter 换行 · Agent 改写按文本模型 token 计费，生成图片另按图像模型计费</span>
            <button type="submit" class="up-btn up-btn--primary" :disabled="busy || !draft.trim() || !chatModelAvailable"><UiIcon :name="busy ? 'loader' : 'sparkles'" :size="15" />{{ busy ? 'Agent 正在思考…' : '发送' }}</button>
          </div>
        </form>
      </section>

      <aside class="up-card up-klong__settings" aria-label="对话画师模型设置">
        <p class="up-kicker">MODEL SETTINGS</p>
        <h2>生成设置</h2>
        <CreativeGroupSelect />
        <label>Agent 文本模型
          <select v-model="chatModel" class="up-input"><option v-for="m in chatModels" :key="m.model" :value="m.model">{{ modelOptionText(m) }}</option></select>
        </label>
        <p v-if="chatModelsLoading && !chatModels.length" class="up-field__hint">正在读取可用文本模型…</p>
        <p v-else-if="chatModelsLoaded && !chatModels.length && !chatModelsError" class="up-field__hint">{{ chatModelsEmptyMessage }}</p>
        <p v-if="chatPriceHint" class="up-field__hint">{{ chatPriceHint }}</p>
        <label>Agent 技能
          <select v-model="skillId" class="up-input"><option v-for="skill in skills" :key="skill.id" :value="skill.id">{{ skill.label }}</option></select>
        </label>
        <p v-if="activeSkill.instruction" class="up-field__hint">{{ activeSkill.description }}</p>
        <label>绘画模型
          <select v-model="imageModel" class="up-input"><option v-for="m in imageModels" :key="m.model" :value="m.model">{{ modelOptionText(m) }}</option></select>
        </label>
        <p v-if="referenceFile" class="up-field__hint">已切换为参考图编辑模型（仅列出支持「图片编辑」的模型）。</p>
        <p v-if="imageModelsLoading && !imageModels.length" class="up-field__hint">正在读取可用绘画模型…</p>
        <p v-else-if="imageModelsLoaded && !imageModels.length && !imageModelsError" class="up-field__hint">{{ imageModelsEmptyMessage }}</p>
        <p v-if="imageEstimateText" class="up-field__hint">{{ imageEstimateText }}</p>
        <div class="up-klong__options">
          <label>尺寸
            <select v-model="size" class="up-input">
              <option v-for="option in sizeOptions" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
          </label>
          <label>质量 <select v-model="quality" class="up-input"><option value="auto">自动</option><option value="high">高质量</option><option value="medium">标准</option><option value="low">快速</option></select></label>
          <label>张数
            <select v-model.number="count" class="up-input">
              <option v-for="n in countOptions" :key="n" :value="n">{{ n }} 张</option>
            </select>
          </label>
        </div>
        <div class="up-klong__refbox">
          <label for="klong-reference" class="up-btn up-btn--sm up-klong__pick">选择参考图（可选）</label>
          <input id="klong-reference" type="file" accept="image/png,image/jpeg,image/webp,image/gif" class="up-klong__file" @change="pickReference" />
          <div v-if="referencePreview" class="up-klong__refpreview">
            <img :src="referencePreview" alt="对话画师参考图" />
            <div><strong>{{ referenceName }}</strong><span>生成时会改用图片编辑接口</span></div>
            <button type="button" class="up-linkbtn" @click="clearReference">移除</button>
          </div>
          <p v-else class="up-field__hint">上传一张图后，Agent 的提示词会用于「基于参考图」的图片编辑；不传则按文生图。</p>
        </div>
        <div v-if="supportsMask" class="up-klong__refbox">
          <div class="up-klong__maskrow">
            <label
              for="klong-mask"
              class="up-btn up-btn--sm up-klong__pick"
              :class="{ 'is-disabled': !referenceFile }"
              :aria-disabled="!referenceFile || undefined"
            >选择蒙版（可选）</label>
            <input
              id="klong-mask"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              class="up-klong__file"
              :disabled="!referenceFile"
              @change="pickMask"
            />
            <button
              type="button"
              class="up-btn up-btn--sm"
              :disabled="!referenceFile || generatingAny"
              :title="!referenceFile ? '请先选择参考图' : (generatingAny ? '图片生成中，请稍后再编辑蒙版' : '在参考图上在线画笔/橡皮绘制蒙版')"
              @click="openMaskEditor"
            >在线画蒙版</button>
          </div>
          <div v-if="maskPreview" class="up-klong__refpreview">
            <img :src="maskPreview" alt="对话画师蒙版" />
            <div><strong>{{ maskName }}</strong><span>透明区域 = 让模型重绘</span></div>
            <button type="button" class="up-linkbtn" @click="clearMask">清除蒙版</button>
          </div>
          <p v-else class="up-field__hint">
            {{ referenceFile ? '可选蒙版（与参考图同尺寸，透明区域代表要重绘的地方）；仅支持蒙版的模型会使用它。不使用蒙版就留空。' : '先选择参考图后，才可选择或在线绘制蒙版。' }}
          </p>
        </div>
        <p v-else class="up-field__hint">当前所选模型不支持蒙版，已隐藏蒙版上传与在线画蒙版。</p>
        <p class="up-field__hint">{{ klongBillingHint }}</p>
        <p v-if="modelsError" class="up-klong__err">
          {{ modelsError }}
          <button type="button" class="up-linkbtn" @click="reloadModels">重试</button>
        </p>
      </aside>
    </div>

    <KlongMaskEditor
      :open="maskEditorOpen"
      :reference-file="referenceFile"
      :existing-mask="maskFile"
      @close="maskEditorOpen = false"
      @apply="applyOnlineMask"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import CreativeGroupSelect from '../components/CreativeGroupSelect.vue'
import CreativeCloudStatus from '../components/CreativeCloudStatus.vue'
import KlongMaskEditor from '../components/KlongMaskEditor.vue'
import KlongTabs from '../components/KlongTabs.vue'
import ImageDropOverlay from '../components/ImageDropOverlay.vue'
import PageHead from '../components/PageHead.vue'
import UiIcon from '../components/UiIcon.vue'
import {
  KLONG_SESSION_FILTER_ALL,
  activeKlongSessionFolder,
  createKlongSessionFolder,
  deleteKlongSessionFolder,
  deleteKlongSessionFolderPlan,
  effectiveKlongSessionFolderId,
  filterKlongSessions,
  klongSessionFolderFilterOptions,
  klongSessionFolderFilterValue,
  moveKlongSessionToFolder,
  normalizeKlongSessionFolderFilter,
  normalizeKlongSessionFolderId,
  renameKlongSessionFolder,
} from '../components/klong/klongSessionFolders'
import { useKlongSessionFolders } from '../components/klong/useKlongSessionFolders'
import { cancelWorkshopTaskPolls, errorMessage, isWorkshopTaskCancelled, workshopApi } from '../api'
import { describeImageDropResult } from '../composables/imageDrop'
import { useImageFileDrop } from '../composables/useImageFileDrop'
import { useCreativeCatalog } from '../composables/useCreativeCatalog'
import { useCreativeCloudState } from '../composables/useCreativeCloudState'
import { useModelCapabilities } from '../composables/useModelCapabilities'
import { readCreativeItem, writeCreativeItem } from '../creativeStorage'
import { effectivePriceCents, formatMoney, priceIsFree, priceText, priceUnitShort } from '../format'
import { addGenBoxLibrary } from '../genboxLibrary'
import { useUserAuthStore } from '../stores/auth'
import { toastSuccess } from '../toast'
import type { CreativeOperation, PriceItem } from '../types'

type KlongGeneration = {
  mode: 'generate' | 'edit'
  model: string
  modelLabel: string
  size: string
  sizeLabel: string
  count: number
  quality: string
  qualityLabel: string
  billing: string
  taskId: string
  status: 'submitting' | 'queued' | 'running' | 'succeeded' | 'failed' | 'detached'
  startedAt: number
  finishedAt?: number
  referenceName?: string
}

type KlongMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  prompt: string
  images: string[]
  error: string
  generating: boolean
  /** The settings and billing snapshot of the latest explicit generation for this reply. */
  generation?: KlongGeneration
}
type KlongSession = { id: string; title: string; messages: KlongMessage[]; updatedAt: number; folderId?: string }

const KLONG_GENERATION_STATUSES: KlongGeneration['status'][] = ['submitting', 'queued', 'running', 'succeeded', 'failed', 'detached']

function textOf(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function normalizeKlongGeneration(raw: unknown): KlongGeneration | undefined {
  if (!raw || typeof raw !== 'object') return undefined
  const value = raw as Record<string, unknown>
  const status = textOf(value.status) as KlongGeneration['status']
  if (!KLONG_GENERATION_STATUSES.includes(status)) return undefined
  const quality = textOf(value.quality) || 'auto'
  return {
    mode: value.mode === 'edit' ? 'edit' : 'generate',
    model: textOf(value.model),
    modelLabel: textOf(value.modelLabel) || textOf(value.model),
    size: textOf(value.size),
    sizeLabel: textOf(value.sizeLabel) || textOf(value.size) || '默认尺寸',
    count: Math.max(1, Math.trunc(Number(value.count) || 1)),
    quality,
    qualityLabel: textOf(value.qualityLabel) || qualityText(quality),
    billing: textOf(value.billing),
    taskId: textOf(value.taskId),
    // A restored tab can no longer watch the poll it started. Keep the task id
    // and tell the user it may still be running instead of pretending it failed.
    status: status === 'submitting' || status === 'queued' || status === 'running' ? 'detached' : status,
    startedAt: Number(value.startedAt) || 0,
    ...(Number(value.finishedAt) ? { finishedAt: Number(value.finishedAt) } : {}),
    ...(textOf(value.referenceName) ? { referenceName: textOf(value.referenceName) } : {}),
  }
}

function normalizeKlongMessages(raw: unknown, limit = 40): KlongMessage[] {
  if (!Array.isArray(raw)) return []
  const list = raw
    .filter((m) => m && typeof m === 'object' && ((m as { role?: unknown }).role === 'user' || (m as { role?: unknown }).role === 'assistant'))
    .map((rawMessage): KlongMessage => {
      const m = rawMessage as Record<string, unknown>
      const generation = normalizeKlongGeneration(m.generation)
      return {
        id: typeof m.id === 'string' && m.id ? m.id : newId(),
        role: m.role as KlongMessage['role'],
        content: textOf(m.content),
        prompt: textOf(m.prompt),
        images: Array.isArray(m.images) ? m.images.filter((url): url is string => typeof url === 'string' && !!url) : [],
        error: textOf(m.error),
        generating: false,
        ...(generation ? { generation } : {}),
      }
    })
  return limit > 0 ? list.slice(-limit) : list
}
function normalizeKlongSessions(raw: unknown): KlongSession[] {
  if (!Array.isArray(raw)) return []
  return raw
    .filter((item) => item && typeof item.id === 'string' && typeof item.title === 'string' && Array.isArray(item.messages))
    .slice(0, 20)
    .map((item): KlongSession => {
      const folderId = normalizeKlongSessionFolderId(item.folderId)
      return {
        id: item.id,
        title: item.title,
        messages: Array.isArray(item.messages) ? normalizeKlongMessages(item.messages, 0) : [],
        updatedAt: Number(item.updatedAt) || Date.now(),
        ...(folderId ? { folderId } : {}),
      }
    })
}

const KEY = 'qm_klong_agent_chat_v1'
const SESSIONS_KEY = 'qm_klong_sessions_v1'
const STUDIO_PREFILL_KEY = 'qm_klong_studio_prefill'
const STUDIO_REFERENCE_PREFILL_KEY = 'qm_klong_studio_reference_prefill'
const QUALITY_LABELS: Record<string, string> = { auto: '自动', high: '高质量', medium: '标准', low: '快速' }
const auth = useUserAuthStore()
const router = useRouter()
const ideas = ['雨夜霓虹街头的橘猫，电影感竖版', '用等距视角画一台透明外壳的复古相机', '给上一轮画面换成水彩插画风格，保留构图']
const skills = [
  { id: 'none', label: '通用创作', description: '', instruction: '' },
  { id: 'ecom', label: '电商主图', description: '主体突出、干净背景、留出标题区、商业摄影光线。', instruction: '电商主图设计：主体居中突出、干净简洁背景、商业摄影柔光，留出标题留白；不要无关文字、水印或杂物。' },
  { id: 'logo', label: '品牌 Logo', description: '简洁矢量标志，适合缩放，不要复杂背景。', instruction: '品牌 Logo 设计：扁平矢量风格、简洁几何图形、单一视觉焦点、无背景或纯色背景、适合缩放；不要照片质感、水印或杂乱装饰。' },
  { id: 'illustration', label: '绘本插画', description: '柔和手绘插画、绘本叙事与温润配色。', instruction: '绘本插画：柔和手绘质感、温润配色、自然光、有故事氛围；构图清楚，避免照片写实与过度锐化。' },
  { id: 'storyboard', label: '电影分镜', description: '分镜镜头语言：景别、主体、动作、光线。', instruction: '电影分镜：按「镜头景别/主体/动作/环境/光线/氛围」组织画面，强调镜头语言和叙事张力；不要随意添加文字。' },
  { id: 'product', label: '产品摄影', description: '棚拍质感、材质细节、干净高级。', instruction: '产品摄影：棚拍布光、干净背景、材质与细节清晰、画面高级有质感；保持产品形态真实，不添加水印或无关文字。' },
]
const messages = ref<KlongMessage[]>([])
const generatingAny = computed(() => messages.value.some((message) => message.generating))
const sessions = ref<KlongSession[]>([])
const klongCloud = useCreativeCloudState({
  channels: [
    {
      namespace: 'klong_chat',
      readState: () => messages.value.slice(-40),
      applyState: (value) => { messages.value = normalizeKlongMessages(value) },
      writeLocal: (value) => { writeCreativeItem(KEY, JSON.stringify(value.slice(-40)), auth.user?.id) },
      normalize: normalizeKlongMessages,
      shouldSeed: (value) => value.length > 0,
    },
    {
      namespace: 'klong_sessions',
      readState: () => sessions.value.slice(0, 20),
      applyState: (value) => { sessions.value = normalizeKlongSessions(value) },
      writeLocal: (value) => { writeCreativeItem(SESSIONS_KEY, JSON.stringify(value.slice(0, 20)), auth.user?.id) },
      normalize: normalizeKlongSessions,
      shouldSeed: (value) => value.length > 0,
    },
  ],
  getUserId: () => auth.user?.id || undefined,
})
const { status: klongCloudStatus, message: klongCloudMessage } = klongCloud
const showSessions = ref(false)
const sessionQuery = ref('')
const sessionFolderFilter = ref(KLONG_SESSION_FILTER_ALL)
const sessionFolderMessage = ref('')
const {
  folders: sessionFolders,
  writeFailed: sessionFoldersWriteFailed,
  persist: persistSessionFolders,
} = useKlongSessionFolders(() => auth.user?.id)
const sessionFolderFilterResolved = computed(() => normalizeKlongSessionFolderFilter(sessionFolderFilter.value, sessionFolders.value))
const activeSessionFolder = computed(() => activeKlongSessionFolder(sessionFolderFilterResolved.value, sessionFolders.value))
const sessionFolderOptions = computed(() => klongSessionFolderFilterOptions(sessions.value, sessionFolders.value))
const filteredSessions = computed(() => filterKlongSessions(sessions.value, {
  folder: sessionFolderFilterResolved.value,
  query: sessionQuery.value,
}, sessionFolders.value))
const sessionEmptyHint = computed(() => (
  sessionQuery.value.trim()
    ? '没有匹配的历史会话：换个关键词，或点「清除筛选」查看全部。'
    : '这个筛选下还没有会话；切回「全部」，用会话右侧的下拉把它移进文件夹。'
))
watch(() => String(auth.user?.id ?? ''), () => {
  sessionFolderFilter.value = KLONG_SESSION_FILTER_ALL
  sessionQuery.value = ''
  sessionFolderMessage.value = ''
}, { flush: 'sync' })
const chatImportInput = ref<HTMLInputElement | null>(null)
const skillId = ref('none')
const activeSkill = computed(() => skills.find((skill) => skill.id === skillId.value) || skills[0])
const draft = ref('')
const error = ref('')
const busy = ref(false)
const imageModel = ref('')
const chatModel = ref('')
const size = ref('')
const quality = ref('auto')
const count = ref(1)
const referenceFile = ref<File | null>(null)
const referencePreview = ref('')
const referenceName = ref('')
let referenceObjectUrl = ''
const maskFile = ref<File | null>(null)
const maskPreview = ref('')
const maskName = ref('')
let maskObjectUrl = ''
const maskEditorOpen = ref(false)
function newId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}
const id = newId

const imageOperation = computed<CreativeOperation>(() => (referenceFile.value ? 'image.edit' : 'image.generate'))
const {
  items: imageModels,
  loading: imageModelsLoading,
  error: imageModelsError,
  loaded: imageModelsLoaded,
  emptyMessage: imageModelsEmptyMessage,
  reload: reloadImageModels,
  ensureLoaded: ensureImageModels,
} = useCreativeCatalog(imageOperation, imageModel)
const {
  items: chatModels,
  loading: chatModelsLoading,
  error: chatModelsError,
  loaded: chatModelsLoaded,
  emptyMessage: chatModelsEmptyMessage,
  reload: reloadChatModels,
  ensureLoaded: ensureChatModels,
} = useCreativeCatalog('chat.complete', chatModel)
const modelsError = computed(() => chatModelsError.value || imageModelsError.value || '')
function reloadModels(): void {
  void reloadImageModels()
  void reloadChatModels()
}
const chatModelAvailable = computed(
  () => !!chatModel.value && chatModels.value.some((item) => item.model === chatModel.value),
)
const imageModelAvailable = computed(
  () => !!imageModel.value && imageModels.value.some((item) => item.model === imageModel.value),
)

const activeChatModel = computed(() => chatModels.value.find((m) => m.model === chatModel.value) || null)
const activeImageModel = computed(() => imageModels.value.find((m) => m.model === imageModel.value) || null)
const { sizeOptions, countOptions, supportsMask } = useModelCapabilities(imageModels, imageModel, size, count)
watch(supportsMask, (supported) => {
  if (!supported) clearMask()
}, { immediate: true })

function modelOptionText(item: PriceItem): string {
  return `${item.display_name || item.model} · ${priceText(item)}`
}

const chatPriceHint = computed(() => {
  const model = activeChatModel.value
  if (!model) return ''
  if (priceIsFree(model)) return '当前文本模型免费，Agent 改写不产生文本模型费用。'
  return `Agent 改写按该文本模型的 token 用量计费（${priceText(model)}），实际金额以调用账单为准。`
})

const imageEstimateText = computed(() => {
  const model = activeImageModel.value
  if (!model) return ''
  if (priceIsFree(model)) return '当前图像模型免费，生成图片不产生模型费用。'
  const cents = effectivePriceCents(model)
  if (model.unit === 'image') {
    const total = cents * Math.max(1, Number(count.value) || 1)
    return `本次约 ${formatMoney(total)}（${count.value} 张 × ${formatMoney(cents)} / 张，按当前单价，实际以调用账单为准）。`
  }
  if (model.unit === 'token') {
    return `图像生成按 token 用量计费（${priceText(model)}），生成前无法精确预估，实际以调用账单为准。`
  }
  return `按 ${priceUnitShort(model.unit)} 计费（${priceText(model)}），实际以调用账单为准。`
})

const klongBillingHint = computed(() => {
  const chat = activeChatModel.value
  const image = activeImageModel.value
  const chatText = chat
    ? (priceIsFree(chat) ? 'Agent 改写当前免费' : `Agent 改写按所选文本模型 token 计费（${priceText(chat)}）`)
    : 'Agent 改写按所选文本模型 token 计费'
  const imageText = image
    ? (priceIsFree(image) ? '生成图片当前免费' : `点「生成这张图」按所选图像模型单价另计（${priceText(image)}）`)
    : '点「生成这张图」按所选图像模型单价计费'
  return `${chatText}；${imageText}。实际金额以调用账单为准。`
})

function qualityText(value: string): string {
  return QUALITY_LABELS[value] || value
}

/** Billing wording snapshotted with each submitted generation, so later setting changes cannot rewrite it. */
function generationBillingText(model: PriceItem | null, n: number): string {
  if (!model) return '费用以调用账单为准。'
  if (priceIsFree(model)) return '当前模型免费，本次不产生模型费用。'
  const cents = effectivePriceCents(model)
  if (model.unit === 'image') {
    const total = cents * Math.max(1, n)
    return `按次计费：${n} 张 × ${formatMoney(cents)} / 张 ≈ ${formatMoney(total)}（实际以调用账单为准）。`
  }
  if (model.unit === 'token') {
    return `按 token 用量计费（${priceText(model)}），生成前无法精确预估，实际以调用账单为准。`
  }
  return `按 ${priceUnitShort(model.unit)} 计费（${priceText(model)}），实际以调用账单为准。`
}

function generateButtonLabel(message: KlongMessage): string {
  if (message.generating) {
    return message.generation?.status === 'queued' ? '排队中…' : '生成中…'
  }
  if (message.generation?.status === 'failed') return '重试生成'
  if (message.images?.length) return '再生成一张'
  return '生成这张图'
}

function generationProgressText(message: KlongMessage): string {
  const generation = message.generation
  if (!generation) return '正在生成图片，通常需要几十秒…'
  if (generation.status === 'submitting') return '正在提交图像任务…'
  if (generation.status === 'queued') return '任务已排队，等待空闲槽位…'
  if (generation.mode === 'edit') return '正在基于参考图编辑图片，通常需要几十秒…'
  return '正在生成图片，通常需要几十秒…'
}

function continueInStudio(message: KlongMessage, url: string): void {
  try {
    if (message.prompt) sessionStorage.setItem(STUDIO_PREFILL_KEY, message.prompt.slice(0, 50000))
    sessionStorage.setItem(STUDIO_REFERENCE_PREFILL_KEY, url)
  } catch { /* noop */ }
  toastSuccess('已带入图片台：提示词 + 上一张结果作为参考图；确认设置后再点生成')
  void router.push('/klong/studio')
}

function applyReferenceFile(file: File): void {
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件作为参考图'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '参考图不能超过 50MB'; return }
  clearMask()
  if (referenceObjectUrl) URL.revokeObjectURL(referenceObjectUrl)
  referenceObjectUrl = URL.createObjectURL(file)
  referenceFile.value = file
  referencePreview.value = referenceObjectUrl
  referenceName.value = file.name
  error.value = ''
}
function pickReference(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  applyReferenceFile(file)
}

const { dragging: dropDragging } = useImageFileDrop({
  enabled: () => !generatingAny.value && !maskEditorOpen.value && !busy.value,
  onFiles: (files) => {
    const file = files[0]
    if (file) applyReferenceFile(file)
  },
  onRejected: (result) => {
    error.value = describeImageDropResult(result)
  },
  onBusy: () => {
    if (maskEditorOpen.value) error.value = '正在编辑蒙版，请稍后再拖入参考图'
    else if (generatingAny.value) error.value = '图片正在生成中，请稍后再拖入参考图'
    else error.value = 'Agent 正在思考或保存，请稍后再拖入参考图'
  },
  onError: () => {
    error.value = '载入参考图失败，请重试'
  },
})
function clearReference(): void {
  clearMask()
  if (referenceObjectUrl) URL.revokeObjectURL(referenceObjectUrl)
  referenceObjectUrl = ''
  referenceFile.value = null
  referencePreview.value = ''
  referenceName.value = ''
}
function pickMask(event: Event): void {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!supportsMask.value) { error.value = '当前模型不支持蒙版'; return }
  if (!referenceFile.value) { error.value = '请先选择参考图，再选择蒙版'; return }
  if (!file.type.startsWith('image/')) { error.value = '请选择图片文件作为蒙版'; return }
  if (file.size > 50 * 1024 * 1024) { error.value = '蒙版不能超过 50MB'; return }
  if (maskObjectUrl) URL.revokeObjectURL(maskObjectUrl)
  maskObjectUrl = URL.createObjectURL(file)
  maskFile.value = file
  maskPreview.value = maskObjectUrl
  maskName.value = file.name
  error.value = ''
}
function clearMask(): void {
  maskEditorOpen.value = false
  if (maskObjectUrl) URL.revokeObjectURL(maskObjectUrl)
  maskObjectUrl = ''
  maskFile.value = null
  maskPreview.value = ''
  maskName.value = ''
}

function openMaskEditor(): void {
  if (!supportsMask.value) { error.value = '当前模型不支持蒙版'; return }
  if (!referenceFile.value) { error.value = '请先选择参考图，再在线画蒙版'; return }
  if (generatingAny.value) { error.value = '图片正在生成中，请稍后再编辑蒙版'; return }
  error.value = ''
  maskEditorOpen.value = true
}

function applyOnlineMask(file: File): void {
  if (!supportsMask.value) { maskEditorOpen.value = false; return }
  if (maskObjectUrl) URL.revokeObjectURL(maskObjectUrl)
  maskObjectUrl = URL.createObjectURL(file)
  maskFile.value = file
  maskPreview.value = maskObjectUrl
  maskName.value = '在线蒙版.png'
  maskEditorOpen.value = false
  error.value = ''
  toastSuccess('已生成在线蒙版，可与参考图一起用于生成')
}
async function useResultAsReference(url: string): Promise<void> {
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error(`图片读取失败 (${response.status})`)
    const blob = await response.blob()
    if (!blob.type.startsWith('image/')) throw new Error('返回内容不是图片')
    clearMask()
    if (referenceObjectUrl) URL.revokeObjectURL(referenceObjectUrl)
    referenceObjectUrl = URL.createObjectURL(blob)
    referenceFile.value = new File([blob], 'klong-result.png', { type: blob.type || 'image/png' })
    referencePreview.value = referenceObjectUrl
    referenceName.value = '上一张生成结果'
    error.value = ''
    toastSuccess('已设为参考图；可点「让 Agent 修改」改写提示词，或编辑提示词后点「生成这张图」按参考图编辑')
  } catch (err) {
    error.value = errorMessage(err, '结果图设为参考图失败，请手动下载后上传')
  }
}

function saveResultToLibrary(message: KlongMessage, url: string): void {
  const result = addGenBoxLibrary({
    url, prompt: message.prompt || message.content || '对话画师生成结果', model: imageModel.value || 'klong', source: 'klong',
  })
  toastSuccess(result === 'added' ? '已存入 图像工坊 · 媒体库（来源：对话画师）' : '这张图已在媒体库中')
}

function save(): void {
  writeCreativeItem(KEY, JSON.stringify(messages.value.slice(-40)), auth.user?.id)
  klongCloud.schedule()
}
function restore(): void {
  try {
    messages.value = normalizeKlongMessages(JSON.parse(readCreativeItem(KEY, auth.user?.id) || '[]'))
  } catch { messages.value = [] }
}

async function send(): Promise<void> {
  const text = draft.value.trim()
  if (!text || busy.value) return
  if (!chatModelAvailable.value) {
    error.value = chatModelsEmptyMessage.value || '当前没有可用的文本模型，请稍后重试'
    return
  }
  const history = messages.value.slice(-8).map((m) => ({ role: m.role, content: m.role === 'assistant' && m.prompt ? `${m.content}\n\n【上一轮提示词】\n${m.prompt}` : m.content }))
  const user: KlongMessage = { id: id(), role: 'user', content: text, prompt: '', images: [], error: '', generating: false }
  messages.value.push(user)
  draft.value = ''
  error.value = ''
  busy.value = true
  try {
    const skillBlock = activeSkill.value.instruction ? `【技能：${activeSkill.value.label}】\n${activeSkill.value.instruction}` : ''
    const hasMask = supportsMask.value && !!maskFile.value
    const referenceBlock = referenceFile.value
      ? `（补充：我会上传一张参考图${hasMask ? '和一张蒙版（透明区域=需要重绘）' : ''}；请给基于参考图进行编辑的提示词，写清保留与要修改的部分${hasMask ? '，并说明只改蒙版区域' : ''}。）`
      : ''
    const messageForAgent = [skillBlock, referenceBlock, text].filter(Boolean).join('\n\n')
    const result = await workshopApi.assistant({ message: messageForAgent, model: chatModel.value, history })
    messages.value.push({ id: id(), role: 'assistant', content: result.reply || '已整理完成。', prompt: result.prompt || '', images: [], error: '', generating: false })
    if (!result.prompt) error.value = 'Agent 这次没有给出绘画提示词，可以继续让它「整理成提示词」。'
  } catch (err) {
    messages.value = messages.value.filter((m) => m.id !== user.id)
    draft.value = text
    error.value = errorMessage(err, 'Agent 暂时不可用，请稍后重试')
  } finally { busy.value = false; save() }
}

async function generate(message: KlongMessage): Promise<void> {
  if (message.generating || !message.prompt) return
  if (!imageModelAvailable.value) {
    message.error = imageModelsEmptyMessage.value || '当前没有可用的图像模型，请稍后重试'
    return
  }
  if (!sizeOptions.value.some((option) => option.value === size.value)) {
    message.error = '当前尺寸不被所选模型支持，请重新选择尺寸'
    return
  }
  if (!countOptions.value.includes(count.value)) {
    message.error = '当前张数超过所选模型的支持上限，请重新选择张数'
    return
  }

  // Freeze everything the user confirmed before the request starts. The
  // snapshot is what the result card later shows, even if settings change.
  const model = activeImageModel.value
  const mode: KlongGeneration['mode'] = referenceFile.value ? 'edit' : 'generate'
  const prompt = message.prompt
  const modelId = imageModel.value
  const n = count.value
  const selectedSize = size.value || ''
  const selectedQuality = quality.value
  const reference = referenceFile.value
  const mask = supportsMask.value && maskFile.value ? maskFile.value : null
  // Must be reactive itself: the request callbacks below mutate this object
  // after it is handed to the message, and raw-object mutations never render.
  const generation = reactive<KlongGeneration>({
    mode,
    model: modelId,
    modelLabel: model?.display_name || modelId,
    size: selectedSize,
    sizeLabel: sizeOptions.value.find((option) => option.value === selectedSize)?.label || selectedSize || '默认尺寸',
    count: n,
    quality: selectedQuality,
    qualityLabel: qualityText(selectedQuality),
    billing: generationBillingText(model, n),
    taskId: '',
    status: mode === 'edit' ? 'running' : 'submitting',
    startedAt: Date.now(),
    ...(mode === 'edit' ? { referenceName: referenceName.value || '参考图' } : {}),
  })
  message.generation = generation
  message.generating = true
  message.error = ''
  try {
    let result
    if (mode === 'edit' && reference) {
      const form = new FormData()
      form.append('prompt', mask ? `${prompt}\n\n已上传蒙版：请仅重绘蒙版透明区域，其他区域保持原样。` : prompt)
      form.append('model', modelId)
      form.append('n', String(n))
      form.append('quality', selectedQuality)
      if (selectedSize) form.append('size', selectedSize)
      form.append('response_format', 'url')
      form.append('images', reference, reference.name)
      if (mask) form.append('mask', mask, mask.name)
      result = await workshopApi.edit(form)
    } else {
      result = await workshopApi.generate(
        { prompt, model: modelId, n, size: selectedSize || null, quality: selectedQuality },
        (task) => {
          // Pure observation: the task is already submitted; this only surfaces its state.
          if (task.id) generation.taskId = task.id
          generation.status = task.status
        },
      )
    }
    const images = (result.data || []).map((item) => String(item.url || '')).filter(Boolean)
    if (!images.length) throw new Error(result.message || '生成完成，但没有返回图片')
    message.images = images
    generation.status = 'succeeded'
    generation.finishedAt = Date.now()
    toastSuccess(`已生成 ${images.length} 张图片`)
  } catch (err) {
    if (isWorkshopTaskCancelled(err)) {
      // Leaving the page stops only this tab's watcher; the backend task keeps running.
      generation.status = 'detached'
      message.error = ''
    } else {
      generation.status = 'failed'
      generation.finishedAt = Date.now()
      const detail = err as { task?: { id?: string } | null }
      if (detail?.task?.id && !generation.taskId) generation.taskId = detail.task.id
      message.error = errorMessage(err, '生成失败，请稍后重试')
    }
  } finally {
    message.generating = false
    save()
  }
}

function askChange(message: KlongMessage): void {
  draft.value = `请帮我修改上一轮画面：${message.prompt || message.content}\n\n我的修改要求：`
  document.getElementById('klong-input')?.focus()
}
async function copyPrompt(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    toastSuccess('已复制提示词')
  } catch {
    error.value = '复制失败，请手动选中提示词复制'
  }
}
function editPrompt(message: KlongMessage): void {
  const value = window.prompt('编辑提示词', message.prompt)
  if (value === null) return
  const next = value.trim().slice(0, 50000)
  if (!next) { error.value = '提示词不能为空'; return }
  message.prompt = next
  error.value = ''
  save()
  toastSuccess('提示词已更新（仅编辑，不发起调用）')
}

function clearChat(): void {
  if (messages.value.length && !window.confirm('清空 对话画师 Agent 对话吗？')) return
  messages.value = []
  error.value = ''
  save()
}
function persistSessions(): void {
  writeCreativeItem(SESSIONS_KEY, JSON.stringify(sessions.value.slice(0, 20)), auth.user?.id)
  klongCloud.schedule()
}
function restoreSessions(): void {
  try {
    sessions.value = normalizeKlongSessions(JSON.parse(readCreativeItem(SESSIONS_KEY, auth.user?.id) || '[]'))
  } catch { sessions.value = [] }
}
function saveSession(): void {
  if (!messages.value.length) { error.value = '当前对话为空，无需保存'; return }
  const firstUser = messages.value.find((m) => m.role === 'user')?.content || '对话画师历史会话'
  const value = window.prompt('会话名称', firstUser.slice(0, 24))
  if (value === null) return
  const title = value.trim().slice(0, 60)
  if (!title) { error.value = '会话名称不能为空'; return }
  const folder = activeSessionFolder.value
  sessions.value = [{
    id: id(), title, messages: JSON.parse(JSON.stringify(messages.value)) as KlongMessage[], updatedAt: Date.now(),
    ...(folder ? { folderId: folder.id } : {}),
  }, ...sessions.value].slice(0, 20)
  persistSessions()
  error.value = ''
  toastSuccess(folder ? `已保存历史会话「${title}」到文件夹「${folder.name}」` : `已保存历史会话「${title}」`)
}
function loadSession(item: KlongSession): void {
  if (messages.value.length && !window.confirm(`载入「${item.title}」会替换当前对话，继续吗？`)) return
  messages.value = normalizeKlongMessages(item.messages, 0)
  error.value = ''
  showSessions.value = false
  save()
  toastSuccess(`已载入「${item.title}」`)
}
function deleteSession(sessionId: string): void {
  sessions.value = sessions.value.filter((item) => item.id !== sessionId)
  persistSessions()
  toastSuccess('已删除历史会话')
}
function sessionFolderValue(item: { folderId?: unknown } | null | undefined): string {
  return effectiveKlongSessionFolderId(item, sessionFolders.value)
}
function clearSessionFilters(): void {
  sessionQuery.value = ''
  sessionFolderFilter.value = KLONG_SESSION_FILTER_ALL
  sessionFolderMessage.value = ''
}
function createFolder(): void {
  const value = window.prompt('新建文件夹名称')
  if (value === null) return
  const result = createKlongSessionFolder(sessionFolders.value, value, id())
  if (!result.ok || !result.folder) { sessionFolderMessage.value = result.message; return }
  sessionFolders.value = result.folders
  persistSessionFolders()
  sessionFolderMessage.value = ''
  toastSuccess(`已新建文件夹「${result.folder.name}」`)
}
function renameFolder(folderId: string): void {
  const folder = sessionFolders.value.find((item) => item.id === folderId)
  if (!folder) { sessionFolderMessage.value = '文件夹不存在，可能已被删除'; return }
  const value = window.prompt('重命名文件夹', folder.name)
  if (value === null) return
  const result = renameKlongSessionFolder(sessionFolders.value, folderId, value)
  if (!result.ok || !result.folder) { sessionFolderMessage.value = result.message; return }
  sessionFolders.value = result.folders
  persistSessionFolders()
  sessionFolderMessage.value = ''
  toastSuccess(`文件夹已重命名为「${result.folder.name}」`)
}
function deleteFolder(folderId: string): void {
  const folder = sessionFolders.value.find((item) => item.id === folderId)
  if (!folder) { sessionFolderMessage.value = '文件夹不存在，可能已被删除'; return }
  const plan = deleteKlongSessionFolderPlan(sessions.value, folderId)
  const detail = plan.cleared
    ? `其中 ${plan.cleared} 条会话会移到「未分组」，不会被删除。`
    : '里面没有会话。'
  if (!window.confirm(`删除文件夹「${folder.name}」吗？${detail}`)) return
  const result = deleteKlongSessionFolder(sessionFolders.value, folderId)
  if (!result.ok) { sessionFolderMessage.value = result.message; return }
  sessionFolders.value = result.folders
  persistSessionFolders()
  if (plan.cleared) {
    sessions.value = plan.sessions
    persistSessions()
  }
  if (sessionFolderFilter.value === klongSessionFolderFilterValue(folderId)) {
    sessionFolderFilter.value = KLONG_SESSION_FILTER_ALL
  }
  sessionFolderMessage.value = ''
  toastSuccess(plan.cleared
    ? `已删除文件夹「${folder.name}」，${plan.cleared} 条会话移到未分组`
    : `已删除文件夹「${folder.name}」`)
}
function moveSessionFolder(sessionId: string, event: Event): void {
  const select = event.target as HTMLSelectElement
  const result = moveKlongSessionToFolder(sessions.value, sessionId, select.value, sessionFolders.value)
  if (!result.ok) {
    sessionFolderMessage.value = result.message
    select.value = sessionFolderValue(sessions.value.find((item) => item.id === sessionId))
    return
  }
  sessions.value = result.sessions
  persistSessions()
  sessionFolderMessage.value = ''
  const folder = sessionFolders.value.find((item) => item.id === select.value)
  toastSuccess(folder ? `已移到文件夹「${folder.name}」` : '已移到未分组')
}

function exportChat(): void {
  const payload = {
    format: 'qingmeng-klong-chat',
    version: 1,
    exportedAt: new Date().toISOString(),
    messages: messages.value,
  }
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `qingmeng-klong-chat-${new Date().toISOString().replace(/[:.]/g, '-')}.json`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  toastSuccess(`已导出 ${messages.value.length} 条对话`)
}
async function importChat(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const parsed = JSON.parse(await file.text())
    const raw = Array.isArray(parsed) ? parsed : parsed?.messages
    if (!Array.isArray(raw)) throw new Error('对话文件格式不对')
    const cleaned = normalizeKlongMessages(raw)
    if (!cleaned.length) throw new Error('对话文件里没有消息')
    if (messages.value.length && !window.confirm(`导入 ${cleaned.length} 条对话会替换当前对话，继续吗？`)) return
    messages.value = cleaned
    error.value = ''
    save()
    toastSuccess(`已导入 ${cleaned.length} 条对话`)
  } catch (err) {
    error.value = errorMessage(err, '对话文件无法解析')
  }
}

watch(messages, save, { deep: true })
onMounted(async () => {
  restore()
  restoreSessions()
  void klongCloud.start()
  try {
    const prefill = sessionStorage.getItem('qm_klong_prefill')
    if (prefill) { draft.value = prefill; sessionStorage.removeItem('qm_klong_prefill') }
  } catch { /* noop */ }
  await Promise.all([ensureImageModels(), ensureChatModels()])
})
onBeforeUnmount(() => { cancelWorkshopTaskPolls(); save(); clearReference() })
</script>

<style scoped>
.up-klong__grid { display: grid; grid-template-columns: minmax(0, 1fr) 290px; gap: 14px; align-items: start; }
.up-klong__chat { padding: 16px; display: flex; flex-direction: column; gap: 10px; min-height: 520px; }
.up-klong__chattop { display: flex; justify-content: space-between; align-items: center; }
.up-klong__chatactions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.up-klong__sessions { border: 1px solid hsl(var(--border)); border-radius: 9px; padding: 9px; display: flex; flex-direction: column; gap: 6px; }
.up-klong__sessionshead { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.up-klong__sessionshead strong { margin-right: 2px; }
.up-klong__sessionshead button { margin-left: auto; }
.up-klong__sessiontools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.up-klong__sessionsearch { flex: 1 1 170px; min-width: 0; }
.up-klong__folderchips { display: flex; flex-wrap: wrap; gap: 5px; }
.up-klong__folderchip { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; min-height: 26px; padding: 2px 8px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: transparent; color: hsl(var(--foreground)); font-size: 11px; line-height: 1.4; cursor: pointer; }
.up-klong__folderchip:hover { background: hsl(var(--muted) / 0.6); }
.up-klong__folderchip.is-active { border-color: hsl(var(--primary)); background: hsl(var(--primary) / 0.1); color: hsl(var(--primary)); }
.up-klong__folderchipname { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.up-klong__folderchipcount { flex: none; font-size: 10px; opacity: .75; }
.up-klong__folderactions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.up-klong__sessionmeta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.up-klong__sessionrow { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; border-top: 1px solid hsl(var(--border)); padding-top: 5px; }
.up-klong__sessionmove { flex: 0 1 116px; min-width: 84px; max-width: 140px; font-size: 11px; padding: 2px 5px; }
.up-klong__sessionopen { flex: 1; text-align: left; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.up-klong__sessionopen strong { font-size: 12px; overflow-wrap: anywhere; }
.up-klong__sessionopen span { font-size: 10px; color: hsl(var(--muted-foreground)); }
.up-klong__chattop h2 { margin: 2px 0 0; }
.up-klong__empty { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 7px; padding: 32px 12px; color: hsl(var(--muted-foreground)); }
.up-klong__empty strong { color: hsl(var(--foreground)); font-size: 16px; }
.up-klong__empty p { margin: 0; font-size: 12px; }
.up-klong__ideas { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; margin-top: 5px; }
.up-klong__log { display: flex; flex-direction: column; gap: 8px; max-height: 620px; overflow: auto; padding-right: 2px; }
.up-klongmsg { border: 1px solid hsl(var(--border)); border-radius: 9px; padding: 9px 11px; }
.up-klongmsg.is-user { background: hsl(var(--primary) / 0.06); margin-left: 12%; }
.up-klongmsg.is-assistant { margin-right: 5%; }
.up-klongmsg__role { font-size: 10px; letter-spacing: .08em; color: hsl(var(--muted-foreground)); text-transform: uppercase; }
.up-klongmsg__text { margin: 3px 0 0; font-size: 13px; line-height: 1.6; white-space: pre-wrap; }
.up-klongmsg__prompt { margin: 6px 0 0; padding: 7px; border-radius: 6px; background: hsl(var(--muted) / 0.6); font-size: 11px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 145px; overflow: auto; }
.up-klongmsg__actions { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 7px; }
.up-klongmsg__gate { margin: 5px 0 0; font-size: 11px; line-height: 1.55; color: hsl(var(--muted-foreground)); }
.up-klongmsg__wait { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 7px; color: hsl(var(--primary)); font-size: 12px; margin-top: 7px; }
.up-klongmsg__taskid { font-size: 10px; opacity: .8; overflow-wrap: anywhere; }
.up-klongmsg__genmeta { display: flex; flex-direction: column; gap: 4px; margin-top: 7px; padding: 7px 9px; border: 1px solid hsl(var(--border)); border-radius: 7px; background: hsl(var(--muted) / 0.3); }
.up-klongmsg__genmetaline { display: flex; flex-wrap: wrap; align-items: center; gap: 3px 8px; font-size: 11px; line-height: 1.5; color: hsl(var(--muted-foreground)); }
.up-klongmsg__mode { display: inline-flex; align-items: center; min-height: 20px; padding: 1px 6px; border: 1px solid hsl(var(--border)); border-radius: 5px; background: hsl(var(--muted) / 0.6); font-size: 10px; font-weight: 600; color: hsl(var(--muted-foreground)); }
.up-klongmsg__billing { margin: 0; font-size: 11px; line-height: 1.55; color: hsl(var(--muted-foreground)); overflow-wrap: anywhere; }
.up-klongmsg__genmetafoot { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 9px; font-size: 10px; color: hsl(var(--muted-foreground)); }
.up-klongmsg__failhint { display: block; margin-top: 2px; font-size: 11px; }
.up-klongmsg__images { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 7px; margin-top: 7px; }
.up-klongmsg__images figure { margin: 0; }
.up-klongmsg__images img { width: 100%; max-height: 420px; object-fit: contain; border-radius: 7px; background: hsl(var(--muted)); }
.up-klongmsg__images figcaption { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 4px 8px; margin-top: 3px; text-align: right; font-size: 11px; }
.up-klong__form { display: flex; flex-direction: column; gap: 5px; border-top: 1px solid hsl(var(--border)); padding-top: 9px; }
.up-klong__form label { font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-klong__sendrow { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.up-klong__settings { padding: 16px; display: flex; flex-direction: column; gap: 8px; }
.up-klong__settings h2 { margin: 2px 0 5px; }
.up-klong__settings label { display: flex; flex-direction: column; gap: 3px; font-size: 12px; color: hsl(var(--muted-foreground)); }
.up-klong__options { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
.up-klong__file { display: none; }
.up-klong__pick { cursor: pointer; flex-direction: row !important; align-items: center; justify-content: center; }
.up-klong__pick.is-disabled { opacity: .55; cursor: not-allowed; pointer-events: none; }
.up-klong__maskrow { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.up-klong__refbox { display: flex; flex-direction: column; gap: 5px; }
.up-klong__refpreview { display: flex; align-items: center; gap: 7px; border: 1px solid hsl(var(--border)); border-radius: 8px; padding: 5px; }
.up-klong__refpreview img { width: 48px; height: 48px; object-fit: cover; border-radius: 5px; }
.up-klong__refpreview div { display: flex; flex-direction: column; gap: 2px; min-width: 0; flex: 1; font-size: 11px; color: hsl(var(--muted-foreground)); }
.up-klong__refpreview strong { color: hsl(var(--foreground)); overflow-wrap: anywhere; }
.up-klong__err { color: hsl(var(--tone-warning-strong, 35 90% 45%)); font-size: 12px; }
@media (max-width: 1000px) { .up-klong__grid { grid-template-columns: 1fr; } }
</style>
