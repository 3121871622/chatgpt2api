<template>
  <div class="up-view up-tasksview">
    <PageHead eyebrow="TASK CENTER" title="任务历史">
      <template #actions>
        <RouterLink to="/workshop/create" class="up-btn"><UiIcon name="sparkles" :size="15" />开始创作</RouterLink>
        <button type="button" class="up-btn" :disabled="actionsBusy" @click="refreshTasks">
          <UiIcon name="refresh" :size="15" :class="{ 'up-task-spin': refreshing }" />刷新
        </button>
      </template>
      图片生成任务会持久保存，刷新或换设备后仍可继续查看；运行中的任务会自动更新，失败后的任务可以重试。
    </PageHead>

    <div class="up-taskstoolbar">
      <div class="up-taskfilters" role="group" aria-label="任务状态筛选">
        <button
          v-for="option in FILTER_OPTIONS"
          :key="option.value"
          type="button"
          class="up-taskfilter"
          :class="{ 'is-active': statusFilter === option.value }"
          :aria-pressed="statusFilter === option.value"
          :disabled="actionsBusy"
          @click="setFilter(option.value)"
        >{{ option.label }}</button>
      </div>
      <p class="up-taskstoolbar__meta" role="status" aria-live="polite">
        <template v-if="loading">正在加载任务…</template>
        <template v-else>共 {{ total }} 个任务<template v-if="pendingCount"> · 正在跟踪 {{ pendingCount }} 个运行中任务</template></template>
      </p>
    </div>

    <div v-if="error && items.length" class="up-alert up-alert--warning up-mb16" role="alert">
      <UiIcon name="alert" :size="16" />
      <div class="up-alert__body">{{ error }} <button type="button" class="up-linkbtn" @click="refreshTasks">重试</button></div>
    </div>

    <div v-if="loading" class="up-tasklist" aria-busy="true" aria-label="正在加载任务历史">
      <div v-for="i in 3" :key="i" class="up-skel up-taskcard__skeleton"></div>
    </div>
    <StateBox v-else-if="error && !items.length" tone="error" title="无法加载任务历史" :message="error">
      <button type="button" class="up-btn up-btn--sm" @click="refreshTasks">重试</button>
    </StateBox>
    <StateBox v-else-if="!items.length" :title="emptyTitle" :message="emptyMessage">
      <button v-if="statusFilter" type="button" class="up-btn up-btn--sm" @click="setFilter('')">查看全部任务</button>
      <RouterLink v-else to="/workshop/create" class="up-btn up-btn--sm">开始生成</RouterLink>
    </StateBox>
    <template v-else>
      <div class="up-tasklist">
        <article v-for="task in items" :key="task.id" class="up-taskcard">
          <header class="up-taskcard__head">
            <div class="up-taskcard__headmain">
              <ToneBadge :label="statusLabel(task.status)" :tone="statusTone(task.status)" />
              <strong class="up-taskcard__model">{{ task.model || '未知模型' }}</strong>
              <span v-if="task.retry_of" class="up-taskcard__retried">重试自 {{ task.retry_of.slice(0, 8) }}</span>
            </div>
            <time class="up-taskcard__time" :datetime="task.created_at">{{ formatDateTime(task.created_at) }}</time>
          </header>

          <p class="up-taskcard__prompt" :title="task.prompt">{{ promptPreview(task.prompt) }}</p>

          <div v-if="task.status === 'failed'" class="up-taskcard__error" role="alert">
            <p class="up-taskcard__errortext">
              <UiIcon name="circle-alert" :size="15" />
              <span>{{ task.error || '任务失败，请稍后重试' }}</span>
            </p>
            <div class="up-taskcard__errorfoot">
              <code v-if="task.error_code">{{ task.error_code }}</code>
              <button
                v-if="task.retryable"
                type="button"
                class="up-btn up-btn--sm up-taskcard__retry"
                :disabled="actionsBusy"
                @click="retryTask(task)"
              >
                <UiIcon :name="isRetrying(task.id) ? 'loader' : 'refresh'" :size="14" />
                {{ isRetrying(task.id) ? '正在提交重试…' : '重试' }}
              </button>
            </div>
          </div>

          <div v-else-if="task.status === 'succeeded'" class="up-taskcard__result">
            <div v-if="taskImages(task).length" class="up-taskcard__images">
              <a
                v-for="(url, index) in taskImages(task)"
                :key="`${task.id}-${index}`"
                :href="url"
                target="_blank"
                rel="noopener noreferrer"
                class="up-taskcard__image"
                :aria-label="`打开任务生成的图片 ${index + 1}`"
              >
                <img :src="url" :alt="`任务生成结果 ${index + 1}`" loading="lazy" />
              </a>
            </div>
            <p v-else class="up-taskcard__emptyresult">{{ task.result?.message || '任务成功，但没有返回图片' }}</p>
            <div v-if="taskImages(task).length" class="up-taskcard__resultlinks">
              <a
                v-for="(url, index) in taskImages(task)"
                :key="`link-${task.id}-${index}`"
                :href="url"
                target="_blank"
                rel="noopener noreferrer"
                class="up-link"
              >打开原图{{ taskImages(task).length > 1 ? ` ${index + 1}` : '' }}</a>
            </div>
          </div>

          <div v-else class="up-taskcard__pending">
            <UiIcon name="loader" :size="16" />
            <span>{{ task.status === 'queued' ? '任务已排队，等待开始…' : '正在生成，页面会自动更新…' }}</span>
          </div>

          <footer class="up-taskcard__foot">
            <span>任务 {{ task.id.slice(0, 8) }}</span>
            <span v-if="task.finished_at">完成于 <time :datetime="task.finished_at">{{ formatDateTime(task.finished_at) }}</time></span>
            <span v-if="task.request?.size">{{ task.request.size }}</span>
            <span v-if="task.request?.quality">质量 {{ task.request.quality }}</span>
          </footer>
        </article>
      </div>

      <div v-if="hasMore" class="up-taskmore">
        <button type="button" class="up-btn" :disabled="actionsBusy" @click="loadMore">
          <UiIcon :name="loadingMore ? 'loader' : 'chevron-down'" :size="15" />
          {{ loadingMore ? '正在加载…' : '加载更多' }}
        </button>
      </div>
      <p v-else class="up-taskend">已显示全部 {{ total }} 个任务</p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import ToneBadge from '../components/ToneBadge.vue'
import UiIcon from '../components/UiIcon.vue'
import { errorMessage, workshopTasksApi } from '../api'
import { formatDateTime } from '../format'
import { toastSuccess } from '../toast'
import type { Tone, WorkshopTask, WorkshopTaskListParams, WorkshopTaskStatus } from '../types'

type TaskFilter = '' | 'active' | 'succeeded' | 'failed'

const FILTER_OPTIONS: { value: TaskFilter; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'active', label: '运行中' },
  { value: 'succeeded', label: '成功' },
  { value: 'failed', label: '失败' },
]
const PAGE_SIZE = 20
const POLL_MS = 2000

const statusFilter = ref<TaskFilter>('')
const items = ref<WorkshopTask[]>([])
const total = ref(0)
const loading = ref(true)
const loadingMore = ref(false)
const refreshing = ref(false)
const error = ref('')
const retryingIds = ref<string[]>([])

let loadToken = 0
let pollTimer: number | null = null
let pollInFlight = false
let disposed = false

function isPending(task: WorkshopTask): boolean {
  return task.status === 'queued' || task.status === 'running'
}
const pendingCount = computed(() => items.value.filter(isPending).length)
const busy = computed(() => loading.value || loadingMore.value || refreshing.value)
const actionsBusy = computed(() => busy.value || retryingIds.value.length > 0)
const hasMore = computed(() => items.value.length < total.value)

function statusLabel(status: WorkshopTaskStatus): string {
  if (status === 'queued') return '排队中'
  if (status === 'running') return '运行中'
  if (status === 'succeeded') return '成功'
  if (status === 'failed') return '失败'
  return String(status || '未知')
}
function statusTone(status: WorkshopTaskStatus): Tone {
  if (status === 'succeeded') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'queued' || status === 'running') return 'info'
  return 'muted'
}
function promptPreview(text: string): string {
  const flat = String(text || '').replace(/\s+/g, ' ').trim()
  if (!flat) return '（无提示词）'
  return flat.length > 180 ? `${flat.slice(0, 179)}…` : flat
}
function taskImages(task: WorkshopTask): string[] {
  const data = task.result?.data
  if (!Array.isArray(data)) return []
  return data.map((item) => String(item?.url || '')).filter(Boolean)
}
function isRetrying(id: string): boolean {
  return retryingIds.value.includes(id)
}
function mergeTasks(existing: WorkshopTask[], incoming: WorkshopTask[]): WorkshopTask[] {
  const seen = new Set(existing.map((task) => task.id))
  const merged = [...existing]
  for (const task of incoming) {
    if (seen.has(task.id)) continue
    seen.add(task.id)
    merged.push(task)
  }
  return merged
}
function sortTasks(list: WorkshopTask[]): WorkshopTask[] {
  return [...list].sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')) || String(b.id).localeCompare(String(a.id)))
}
const emptyTitle = computed(() => {
  if (statusFilter.value === 'active') return '当前没有运行中的任务'
  if (statusFilter.value === 'succeeded') return '还没有成功的任务'
  if (statusFilter.value === 'failed') return '还没有失败的任务'
  return '还没有任务'
})
const emptyMessage = computed(() => {
  if (statusFilter.value === 'active') return '提交图片生成任务后，排队和生成中的任务会出现在这里。'
  if (statusFilter.value === 'succeeded') return '成功完成的任务会保留结果，可随时回来查看原图。'
  if (statusFilter.value === 'failed') return '失败的任务会显示原因和错误码，并可在这里重试。'
  return '提交一次图片生成后，任务会保存在这里，刷新或换设备也能继续查看。'
})

async function fetchList(reset: boolean): Promise<{ items: WorkshopTask[]; total: number }> {
  if (statusFilter.value === 'active') {
    const current = reset ? [] : items.value
    const queuedOffset = reset ? 0 : current.filter((task) => task.status === 'queued').length
    const runningOffset = reset ? 0 : current.filter((task) => task.status === 'running').length
    const [queued, running] = await Promise.all([
      workshopTasksApi.list({ limit: PAGE_SIZE, offset: queuedOffset, status: 'queued' }),
      workshopTasksApi.list({ limit: PAGE_SIZE, offset: runningOffset, status: 'running' }),
    ])
    const incoming = mergeTasks(queued.items, running.items)
    const overlap = queued.items.some((task) => running.items.some((other) => other.id === task.id))
    const next = reset ? sortTasks(incoming) : mergeTasks(items.value, incoming)
    return { items: next, total: overlap ? Math.max(Number(queued.total) || 0, Number(running.total) || 0) : (Number(queued.total) || 0) + (Number(running.total) || 0) }
  }
  const params: WorkshopTaskListParams = { limit: PAGE_SIZE, offset: reset ? 0 : items.value.length }
  if (statusFilter.value) params.status = statusFilter.value
  const response = await workshopTasksApi.list(params)
  return {
    items: reset ? response.items : mergeTasks(items.value, response.items),
    total: Number(response.total) || 0,
  }
}

function stopPoll(): void {
  if (pollTimer !== null) {
    window.clearTimeout(pollTimer)
    pollTimer = null
  }
}

function schedulePoll(delay = POLL_MS): void {
  if (disposed || document.visibilityState === 'hidden' || !pendingCount.value) return
  if (pollTimer !== null) window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(() => {
    pollTimer = null
    void pollActiveTasks()
  }, delay)
}

async function pollActiveTasks(): Promise<void> {
  if (disposed || pollInFlight || document.visibilityState === 'hidden') return
  const active = items.value.filter(isPending)
  if (!active.length) return
  pollInFlight = true
  let becameTerminal = false
  try {
    for (const current of active) {
      if (disposed || document.visibilityState === 'hidden') break
      try {
        const response = await workshopTasksApi.get(current.id)
        if (disposed) return
        const index = items.value.findIndex((task) => task.id === current.id)
        if (index < 0) continue
        const previous = items.value[index]
        const next = [...items.value]
        next[index] = response.task
        items.value = next
        if (isPending(previous) && !isPending(response.task)) becameTerminal = true
      } catch {
        // A transient poll failure must not blank the list; the next tick retries.
      }
    }
  } finally {
    pollInFlight = false
  }
  if (disposed) return
  if (becameTerminal && statusFilter.value === 'active') {
    const before = items.value.length
    items.value = items.value.filter(isPending)
    total.value = Math.max(items.value.length, total.value - (before - items.value.length))
  }
  schedulePoll()
}

async function loadTasks(reset: boolean): Promise<void> {
  const token = ++loadToken
  stopPoll()
  if (reset) {
    if (items.value.length) refreshing.value = true
    else loading.value = true
  } else {
    loadingMore.value = true
  }
  error.value = ''
  try {
    const result = await fetchList(reset)
    if (token !== loadToken) return
    items.value = result.items
    total.value = result.total
  } catch (err) {
    if (token === loadToken) error.value = errorMessage(err, '加载任务历史失败，请稍后重试')
  } finally {
    if (token === loadToken) {
      loading.value = false
      loadingMore.value = false
      refreshing.value = false
      schedulePoll()
    }
  }
}

function refreshTasks(): void {
  if (actionsBusy.value) return
  void loadTasks(true)
}

function setFilter(value: TaskFilter): void {
  if (actionsBusy.value || statusFilter.value === value) return
  statusFilter.value = value
  void loadTasks(true)
}

function loadMore(): void {
  if (actionsBusy.value || !hasMore.value) return
  void loadTasks(false)
}

async function retryTask(task: WorkshopTask): Promise<void> {
  if (!task.retryable || task.status !== 'failed' || actionsBusy.value || isRetrying(task.id)) return
  retryingIds.value = [...retryingIds.value, task.id]
  error.value = ''
  try {
    const response = await workshopTasksApi.retry(task.id)
    const child = response.task
    toastSuccess('已提交重试，正在跟踪新任务')
    if (statusFilter.value !== '') statusFilter.value = ''
    await loadTasks(true)
    if (!items.value.some((item) => item.id === child.id)) {
      items.value = [child, ...items.value]
      total.value = Math.max(total.value, items.value.length)
    }
    schedulePoll()
  } catch (err) {
    error.value = errorMessage(err, '重试失败，请稍后重试')
  } finally {
    retryingIds.value = retryingIds.value.filter((id) => id !== task.id)
  }
}

function onVisibilityChange(): void {
  if (document.visibilityState === 'hidden') {
    stopPoll()
  } else if (pendingCount.value) {
    schedulePoll(0)
  }
}

onMounted(() => {
  document.addEventListener('visibilitychange', onVisibilityChange)
  void loadTasks(true)
})
onBeforeUnmount(() => {
  disposed = true
  stopPoll()
  document.removeEventListener('visibilitychange', onVisibilityChange)
})
</script>

<style scoped>
.up-tasksview { gap: 0; }
.up-taskstoolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 12px; }
.up-taskfilters { display: inline-flex; flex-wrap: wrap; gap: 3px; padding: 3px; border: 1px solid hsl(var(--border)); border-radius: 9px; background: hsl(var(--muted) / 0.3); }
.up-taskfilter { min-width: 48px; min-height: 32px; padding: 0 12px; border: 0; border-radius: 6px; background: transparent; color: hsl(var(--muted-foreground)); font-size: 12px; cursor: pointer; }
.up-taskfilter:hover:not(:disabled) { color: hsl(var(--foreground)); }
.up-taskfilter.is-active { background: hsl(var(--card)); color: hsl(var(--foreground)); font-weight: 600; box-shadow: 0 1px 2px hsl(var(--foreground) / 0.08); }
.up-taskfilter:disabled { cursor: not-allowed; opacity: .65; }
.up-taskstoolbar__meta { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-tasklist { display: flex; flex-direction: column; gap: 10px; }
.up-taskcard { display: flex; flex-direction: column; gap: 8px; min-width: 0; padding: 12px 14px; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card)); }
.up-taskcard__head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; }
.up-taskcard__headmain { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; min-width: 0; }
.up-taskcard__model { min-width: 0; color: hsl(var(--foreground)); font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }
.up-taskcard__retried { color: hsl(var(--muted-foreground)); font-family: var(--font-mono); font-size: 10px; }
.up-taskcard__time { flex: none; color: hsl(var(--muted-foreground)); font-size: 11px; white-space: nowrap; }
.up-taskcard__prompt { display: -webkit-box; margin: 0; overflow: hidden; color: hsl(var(--foreground)); font-size: 13px; line-height: 1.65; overflow-wrap: anywhere; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.up-taskcard__pending { display: flex; align-items: center; gap: 7px; color: hsl(var(--primary)); font-size: 12px; line-height: 1.6; }
.up-taskcard__pending .up-icon { flex: none; animation: up-task-spin 1s linear infinite; }
.up-taskcard__error { display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; border: 1px solid hsl(var(--destructive) / .3); border-radius: 8px; background: hsl(var(--destructive) / .06); color: hsl(var(--destructive)); }
.up-taskcard__errortext { display: flex; align-items: flex-start; gap: 6px; margin: 0; font-size: 12px; line-height: 1.55; overflow-wrap: anywhere; }
.up-taskcard__errortext .up-icon { flex: none; margin-top: 2px; }
.up-taskcard__errorfoot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 7px; }
.up-taskcard__errorfoot code { padding: 1px 6px; border-radius: 4px; background: hsl(var(--background) / .65); color: hsl(var(--muted-foreground)); font-family: var(--font-mono); font-size: 10px; overflow-wrap: anywhere; }
.up-taskcard__result { display: flex; flex-direction: column; gap: 6px; }
.up-taskcard__images { display: grid; grid-template-columns: repeat(auto-fill, minmax(92px, 1fr)); gap: 6px; }
.up-taskcard__image { display: block; overflow: hidden; aspect-ratio: 1 / 1; border-radius: 7px; background: hsl(var(--muted)); }
.up-taskcard__image img { display: block; width: 100%; height: 100%; object-fit: cover; }
.up-taskcard__emptyresult { margin: 0; color: hsl(var(--muted-foreground)); font-size: 12px; }
.up-taskcard__resultlinks { display: flex; flex-wrap: wrap; gap: 4px 12px; }
.up-taskcard__resultlinks .up-link { font-size: 12px; }
.up-taskcard__foot { display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 1px; color: hsl(var(--muted-foreground)); font-size: 10px; line-height: 1.5; }
.up-taskcard__skeleton { height: 116px; border-radius: 12px; }
.up-taskmore { display: flex; justify-content: center; padding: 14px 0 2px; }
.up-taskend { margin: 12px 0 0; color: hsl(var(--muted-foreground)); font-size: 11px; text-align: center; }
.up-task-spin { animation: up-task-spin 1s linear infinite; }
@keyframes up-task-spin { to { transform: rotate(360deg); } }
@media (max-width: 640px) {
  .up-taskcard { padding: 11px 11px; }
  .up-taskcard__images { grid-template-columns: repeat(auto-fill, minmax(78px, 1fr)); }
  .up-taskstoolbar__meta { flex-basis: 100%; }
  .up-taskfilter { min-height: 34px; padding: 0 11px; }
}
</style>
