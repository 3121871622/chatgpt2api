<template>
  <div class="apidocs-page">
    <PagePanel class="apidocs-panel">
      <header class="apidocs-head">
        <div class="apidocs-head-copy">
          <p class="apidocs-eyebrow">DEVELOPER / API REFERENCE</p>
          <h1>API 文档</h1>
          <p class="apidocs-lede">
            从实时 OpenAPI 生成的后台接口文档：包含全部管理台 /api、对外 /v1、认证与公共资源接口；
            每个接口列出请求方法、路径、鉴权方式、参数、请求体格式、响应状态与 cURL 示例。
          </p>
        </div>
        <div class="apidocs-head-side">
          <span v-if="reference" class="apidocs-version">
            v{{ reference.version }} · {{ reference.total }} 个接口
          </span>
          <Button
            size="sm"
            variant="outline"
            :disabled="loading"
            @click="load(true)"
          >
            <Icon icon="lucide:refresh-cw" class="apidocs-btn-icon" />
            {{ loading ? '刷新中…' : '刷新文档' }}
          </Button>
        </div>
      </header>

      <div v-if="error" class="apidocs-error" role="alert">
        <div>
          <p class="apidocs-error-title">API 文档加载失败</p>
          <p class="apidocs-error-text">{{ error }}</p>
        </div>
        <Button size="xs" variant="outline" :disabled="loading" @click="load(true)">重试</Button>
      </div>

      <div v-if="!reference" class="apidocs-loading" aria-live="polite">
        <span class="apidocs-skeleton apidocs-skeleton--wide" />
        <span class="apidocs-skeleton" />
        <span class="apidocs-skeleton apidocs-skeleton--short" />
        <p>{{ loading ? '正在读取 API 文档数据…' : '暂无 API 文档数据' }}</p>
      </div>

      <template v-else>
        <div class="apidocs-metrics" aria-label="接口概览">
          <div class="apidocs-metric">
            <span class="apidocs-metric-label">全部接口</span>
            <strong class="apidocs-metric-value">{{ reference.total }}</strong>
          </div>
          <div class="apidocs-metric">
            <span class="apidocs-metric-label">GET 查询</span>
            <strong class="apidocs-metric-value">{{ reference.methods.GET || 0 }}</strong>
          </div>
          <div class="apidocs-metric">
            <span class="apidocs-metric-label">POST 提交</span>
            <strong class="apidocs-metric-value">{{ reference.methods.POST || 0 }}</strong>
          </div>
          <div class="apidocs-metric">
            <span class="apidocs-metric-label">JSON / multipart 请求体</span>
            <strong class="apidocs-metric-value">
              {{ reference.content_types['application/json'] || 0 }}
              <small>/ {{ reference.content_types['multipart/form-data'] || 0 }}</small>
            </strong>
          </div>
        </div>

        <div class="apidocs-toolbar">
          <label class="apidocs-search">
            <Icon icon="lucide:search" class="apidocs-search-icon" />
            <input
              v-model="keyword"
              type="search"
              placeholder="搜索路径、标题、参数或说明…"
              aria-label="搜索接口文档"
              autocomplete="off"
            />
            <button
              v-if="keyword"
              type="button"
              class="apidocs-search-clear"
              aria-label="清空搜索"
              @click="keyword = ''"
            >
              <Icon icon="lucide:x" />
            </button>
          </label>

          <div class="apidocs-method-tabs" role="tablist" aria-label="按请求方法筛选">
            <button
              v-for="method in methodTabOptions"
              :key="method.key"
              type="button"
              class="apidocs-method-tab"
              :class="{ 'is-active': methodFilter === method.key }"
              role="tab"
              :aria-selected="methodFilter === method.key"
              @click="methodFilter = method.key"
            >
              {{ method.label }}
              <span>{{ method.count }}</span>
            </button>
          </div>

          <label class="apidocs-group-select">
            <span>分组</span>
            <select v-model="groupFilter" aria-label="按接口分组筛选">
              <option value="all">全部分组（{{ reference.total }}）</option>
              <option v-for="group in reference.groups" :key="group.key" :value="group.key">
                {{ group.label }}（{{ group.count }}）
              </option>
            </select>
          </label>
        </div>

        <div v-if="filteredEndpoints.length" class="apidocs-workspace">
          <aside class="apidocs-index" aria-label="接口列表">
            <div class="apidocs-index-head">
              <span>接口列表</span>
              <span>{{ filteredEndpoints.length }} / {{ reference.total }}</span>
            </div>
            <div class="apidocs-list" role="listbox" aria-label="接口列表">
              <button
                v-for="endpoint in filteredEndpoints"
                :key="endpoint.id"
                type="button"
                class="apidocs-list-item"
                :class="{ 'is-active': selectedId === endpoint.id }"
                role="option"
                :aria-selected="selectedId === endpoint.id"
                @click="selectEndpoint(endpoint.id)"
              >
                <span class="method-badge" :data-method="endpoint.method">{{ endpoint.method }}</span>
                <span class="apidocs-list-copy">
                  <code>{{ endpoint.path }}</code>
                  <small>{{ endpoint.title }}</small>
                </span>
              </button>
            </div>
          </aside>

          <article v-if="selected" class="apidocs-detail" :aria-label="`${selected.method} ${selected.path} 接口文档`">
            <div class="apidocs-detail-head">
              <span class="method-badge method-badge--lg" :data-method="selected.method">{{ selected.method }}</span>
              <div class="apidocs-detail-title">
                <h2>{{ selected.title }}</h2>
                <div class="apidocs-path-row">
                  <code class="apidocs-path">{{ selected.path }}</code>
                  <button
                    type="button"
                    class="apidocs-copy-inline"
                    :aria-label="`复制 ${selected.method} ${selected.path}`"
                    @click="copyText(`${selected.method} ${selected.path}`, 'path')"
                  >
                    <Icon :icon="copied === 'path' ? 'lucide:check' : 'lucide:copy'" />
                    {{ copied === 'path' ? '已复制' : '复制' }}
                  </button>
                </div>
              </div>
            </div>

            <div class="apidocs-detail-body">
              <p v-if="selected.summary && selected.summary !== selected.title" class="apidocs-summary">
                {{ selected.summary }}
              </p>
              <p class="apidocs-description">{{ selected.description }}</p>

              <div class="apidocs-facts">
                <div class="apidocs-fact">
                  <span>认证</span>
                  <strong>{{ selected.auth.label }}</strong>
                </div>
                <div class="apidocs-fact">
                  <span>请求格式</span>
                  <strong>{{ requestFormatLabel }}</strong>
                </div>
                <div class="apidocs-fact">
                  <span>所属分组</span>
                  <strong>{{ groupLabel(selected.group) }}</strong>
                </div>
              </div>

              <div class="apidocs-auth">
                <div class="apidocs-auth-top">
                  <span class="apidocs-section-kicker">AUTH</span>
                  <strong>{{ selected.auth.label }}</strong>
                </div>
                <p>{{ selected.auth.description }}</p>
                <code v-if="authHeaderLine" class="apidocs-auth-code">{{ authHeaderLine }}</code>
              </div>

              <section v-if="selected.parameters.length" class="doc-section">
                <div class="section-head">
                  <h3>请求参数</h3>
                  <span class="section-count">{{ selected.parameters.length }} 项</span>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>参数</th>
                        <th>位置</th>
                        <th>类型</th>
                        <th>必填</th>
                        <th>说明</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="param in selected.parameters" :key="`${param.in}-${param.name}`">
                        <td><code class="param-name">{{ param.name }}</code></td>
                        <td>{{ locationLabel(param.in) }}</td>
                        <td><span class="type-text">{{ param.type }}</span></td>
                        <td>
                          <span :class="param.required ? 'required-mark' : 'optional-mark'">
                            {{ param.required ? '必填' : '可选' }}
                          </span>
                        </td>
                        <td>
                          <div class="param-desc">{{ param.description || '—' }}</div>
                          <div
                            v-if="param.default !== undefined || param.example !== undefined || param.enum?.length"
                            class="param-meta"
                          >
                            <span v-if="param.default !== undefined">
                              默认：<code>{{ displayValue(param.default) }}</code>
                            </span>
                            <span v-if="param.example !== undefined">
                              示例：<code>{{ displayValue(param.example) }}</code>
                            </span>
                            <span v-if="param.enum?.length">
                              可选值：<code>{{ param.enum.join(' / ') }}</code>
                            </span>
                          </div>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <section class="doc-section">
                <div class="section-head">
                  <h3>请求体</h3>
                  <span v-if="selected.request_body" class="section-count">
                    {{ selected.request_body.required ? '必填' : '可选' }}
                  </span>
                </div>

                <template v-if="selected.request_body">
                  <div class="apidocs-content-types">
                    <span>Content-Type</span>
                    <code v-for="type in selected.request_body.content_types" :key="type">{{ type }}</code>
                  </div>
                  <p v-if="selected.request_body.notes?.length" class="apidocs-body-note">
                    {{ selected.request_body.notes.join(' ') }}
                  </p>

                  <template v-if="selected.request_body.fields.length">
                    <div class="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>字段</th>
                            <th>类型</th>
                            <th>必填</th>
                            <th>说明</th>
                          </tr>
                        </thead>
                        <tbody>
                          <tr v-for="field in selected.request_body.fields" :key="field.name">
                            <td><code class="param-name">{{ field.name }}</code></td>
                            <td><span class="type-text">{{ field.type }}</span></td>
                            <td>
                              <span :class="field.required ? 'required-mark' : 'optional-mark'">
                                {{ field.required ? '必填' : '可选' }}
                              </span>
                            </td>
                            <td>
                              <div class="param-desc">{{ field.description || '—' }}</div>
                              <div
                                v-if="field.default !== undefined || field.example !== undefined || field.enum?.length"
                                class="param-meta"
                              >
                                <span v-if="field.default !== undefined">
                                  默认：<code>{{ displayValue(field.default) }}</code>
                                </span>
                                <span v-if="field.example !== undefined">
                                  示例：<code>{{ displayValue(field.example) }}</code>
                                </span>
                                <span v-if="field.enum?.length">
                                  可选值：<code>{{ field.enum.join(' / ') }}</code>
                                </span>
                              </div>
                            </td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                    <p v-if="selected.request_body.fields_truncated" class="apidocs-hint">
                      字段较多，仅展示前 {{ selected.request_body.fields.length }} 项；其余字段请以 OpenAPI 原始 schema 或接口实现为准。
                    </p>
                  </template>

                  <div v-if="hasBodyExample" class="apidocs-example">
                    <div class="example-head">
                      <span>{{ selected.request_body.content_types.includes('multipart/form-data') ? '请求体示例（JSON 写法）' : '请求体示例' }}</span>
                      <button
                        type="button"
                        class="apidocs-copy-inline"
                        @click="copyText(prettyBodyExample, 'body')"
                      >
                        <Icon :icon="copied === 'body' ? 'lucide:check' : 'lucide:copy'" />
                        {{ copied === 'body' ? '已复制' : '复制 JSON' }}
                      </button>
                    </div>
                    <pre class="pre-block">{{ prettyBodyExample }}</pre>
                  </div>
                </template>
                <p v-else class="apidocs-no-body">
                  无请求体。{{ selected.parameters.some(param => param.in === 'query' || param.in === 'path')
                    ? '参数通过路径或查询字符串传递。'
                    : '这是一个动作接口，只需携带鉴权信息调用。' }}
                </p>
              </section>

              <section class="doc-section">
                <div class="section-head">
                  <h3>响应</h3>
                  <span class="section-count">{{ selected.responses.length }} 种状态</span>
                </div>
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>状态码</th>
                        <th>说明</th>
                        <th>响应格式</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="response in selected.responses" :key="response.status">
                        <td>
                          <span class="status-code" :data-status="response.status">{{ response.status }}</span>
                        </td>
                        <td>{{ response.description }}</td>
                        <td>
                          <span v-if="response.content_types.length" class="type-text">
                            {{ response.content_types.join(' / ') }}
                          </span>
                          <span v-else class="optional-mark">无响应体</span>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </section>

              <section v-if="selected.notes.length" class="doc-section">
                <div class="section-head">
                  <h3>调用说明</h3>
                </div>
                <ul class="apidocs-notes">
                  <li v-for="(note, index) in selected.notes" :key="index">{{ note }}</li>
                </ul>
              </section>

              <section class="doc-section">
                <div class="section-head section-head--split">
                  <h3>cURL 示例</h3>
                  <button
                    type="button"
                    class="apidocs-copy-inline"
                    @click="copyText(displayCurl, 'curl')"
                  >
                    <Icon :icon="copied === 'curl' ? 'lucide:check' : 'lucide:copy'" />
                    {{ copied === 'curl' ? '已复制 cURL' : '复制 cURL' }}
                  </button>
                </div>
                <pre class="pre-block curl-block">{{ displayCurl }}</pre>
                <p class="apidocs-hint">
                  示例已把 <code>&#123;&#123;BASE_URL&#125;&#125;</code> 替换为当前服务地址
                  <span v-if="selected.auth.type === 'admin' || selected.auth.type === 'optional'">
                    ，<code>&#123;&#123;ADMIN_TOKEN&#125;&#125;</code> 使用当前登录密钥
                  </span>
                  ；<code>&#123;&#123;API_KEY&#125;&#125;</code> 请替换为在「系统设置 → 用户密钥与额度」创建的 API Key。
                  文档生成于 {{ generatedAtLabel }}。
                </p>
              </section>
            </div>
          </article>
        </div>

        <div v-else class="apidocs-empty">
          <Icon icon="lucide:search-x" />
          <p>没有匹配的接口</p>
          <span>试试调整搜索关键词、请求方法或分组筛选。</span>
          <Button size="xs" variant="outline" @click="resetFilters">清空筛选</Button>
        </div>
      </template>
    </PagePanel>
  </div>
</template>

<script setup lang="ts">
import { Icon } from '@iconify/vue'
import { Button } from 'nanocat-ui'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { fetchApiReference, type ApiDocEndpoint, type ApiDocReference } from '@/api/apiDocs'
import { getAuthToken } from '@/api/client'
import PagePanel from '@/components/ai/PagePanel.vue'
import { errorMessage } from '@/lib/errorMessage'
import { writeClipboardText } from '@/lib/clipboard'

type MethodFilter = 'ALL' | 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'

const METHOD_TABS: readonly MethodFilter[] = ['ALL', 'GET', 'POST', 'PUT', 'PATCH', 'DELETE']
const CONTENT_LABELS: Record<string, string> = {
  'application/json': 'JSON',
  'multipart/form-data': 'multipart',
  'application/x-www-form-urlencoded': 'form',
}
const LOCATION_LABELS: Record<string, string> = {
  path: '路径',
  query: '查询',
  header: '请求头',
  cookie: 'Cookie',
}

const route = useRoute()
const reference = ref<ApiDocReference | null>(null)
const loading = ref(true)
const error = ref('')
const keyword = ref('')
const methodFilter = ref<MethodFilter>('ALL')
const groupFilter = ref('all')
const selectedId = ref('')
const copied = ref('')
let copiedTimer: ReturnType<typeof setTimeout> | null = null

const methodTabOptions = computed(() => {
  const methods = reference.value?.methods || {}
  return METHOD_TABS.map(key => ({
    key,
    label: key === 'ALL' ? '全部' : key,
    count: key === 'ALL' ? reference.value?.total || 0 : methods[key] || 0,
  }))
})

const groupLabels = computed<Record<string, string>>(() => {
  const labels: Record<string, string> = {}
  for (const group of reference.value?.groups || []) labels[group.key] = group.label
  return labels
})

const endpointSearchText = computed<Record<string, string>>(() => {
  const result: Record<string, string> = {}
  for (const endpoint of reference.value?.endpoints || []) {
    result[endpoint.id] = [
      endpoint.method,
      endpoint.path,
      endpoint.title,
      endpoint.summary,
      endpoint.description,
      ...endpoint.parameters.map(param => `${param.name} ${param.description}`),
      ...endpoint.notes,
    ].join(' ').toLowerCase()
  }
  return result
})

const filteredEndpoints = computed<ApiDocEndpoint[]>(() => {
  const tokens = keyword.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
  return (reference.value?.endpoints || []).filter((endpoint) => {
    if (methodFilter.value !== 'ALL' && endpoint.method !== methodFilter.value) return false
    if (groupFilter.value !== 'all' && endpoint.group !== groupFilter.value) return false
    if (!tokens.length) return true
    const haystack = endpointSearchText.value[endpoint.id] || ''
    return tokens.every(token => haystack.includes(token))
  })
})

const selected = computed<ApiDocEndpoint | null>(() => {
  return filteredEndpoints.value.find(endpoint => endpoint.id === selectedId.value) || null
})

const prettyBodyExample = computed(() => {
  const example = selected.value?.request_body?.example
  if (example === undefined || example === null) return ''
  try {
    return JSON.stringify(example, null, 2)
  } catch {
    return String(example)
  }
})

const hasBodyExample = computed(() => {
  const example = selected.value?.request_body?.example
  return example !== undefined && example !== null && String(prettyBodyExample.value).trim() !== ''
})

const requestFormatLabel = computed(() => {
  const endpoint = selected.value
  if (!endpoint) return ''
  if (!endpoint.content_types.length) return endpoint.method === 'GET' ? '无请求体 · 查询参数' : '无请求体'
  return endpoint.content_types.map(type => CONTENT_LABELS[type] || type).join(' / ')
})

const authHeaderLine = computed(() => {
  const header = selected.value?.auth.header || ''
  if (!header) return ''
  return header.replaceAll('{{ADMIN_TOKEN}}', getAuthToken() || '{{ADMIN_TOKEN}}')
})

const displayCurl = computed(() => {
  const endpoint = selected.value
  if (!endpoint) return ''
  const origin = typeof window !== 'undefined' ? window.location.origin : ''
  return endpoint.curl
    .replaceAll('{{BASE_URL}}', origin)
    .replaceAll('{{ADMIN_TOKEN}}', getAuthToken() || '{{ADMIN_TOKEN}}')
})

const generatedAtLabel = computed(() => {
  const timestamp = reference.value?.generated_at
  if (!timestamp) return ''
  return new Date(timestamp * 1000).toLocaleString('zh-CN', { hour12: false })
})

function groupLabel(key: string): string {
  return groupLabels.value[key] || key
}

function locationLabel(location: string): string {
  return LOCATION_LABELS[location] || location
}

function displayValue(value: unknown): string {
  if (typeof value === 'string') return value === '' ? '""' : value
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function selectEndpoint(id: string) {
  selectedId.value = id
  copied.value = ''
  if (typeof window !== 'undefined' && window.matchMedia('(max-width: 960px)').matches) {
    void nextTick(() => {
      document.querySelector('.apidocs-detail')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    })
  }
}

function resetFilters() {
  keyword.value = ''
  methodFilter.value = 'ALL'
  groupFilter.value = 'all'
}

function pickInitialEndpoint() {
  const endpoints = reference.value?.endpoints || []
  if (!endpoints.length) return
  if (selectedId.value && endpoints.some(endpoint => endpoint.id === selectedId.value)) return
  const fromQuery = typeof route.query.endpoint === 'string' ? route.query.endpoint.trim() : ''
  const requested = fromQuery && endpoints.find(endpoint => endpoint.id === fromQuery)
  const publicDefault = endpoints.find(endpoint => endpoint.id === 'POST /v1/images/generations')
    || endpoints.find(endpoint => endpoint.group === 'external')
  selectedId.value = requested?.id || publicDefault?.id || endpoints[0].id
}

async function load(force = false) {
  loading.value = true
  error.value = ''
  try {
    // The response is ~257KB; share it between mount cycles instead of
    // re-downloading on every visit. The explicit refresh button forces a
    // fresh copy.
    reference.value = await fetchApiReference({ force })
    pickInitialEndpoint()
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    loading.value = false
  }
}

async function copyText(value: string, target: string) {
  if (!value) return
  try {
    await writeClipboardText(value)
    copied.value = target
    if (copiedTimer) clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => {
      if (copied.value === target) copied.value = ''
    }, 1800)
  } catch {
    copied.value = ''
  }
}

watch(filteredEndpoints, (endpoints) => {
  if (!endpoints.length) return
  if (!endpoints.some(endpoint => endpoint.id === selectedId.value)) {
    selectedId.value = endpoints[0].id
  }
})

onMounted(() => {
  void load()
})

onBeforeUnmount(() => {
  if (copiedTimer) clearTimeout(copiedTimer)
})
</script>

<style scoped>
.apidocs-page {
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.apidocs-panel {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.9rem;
}

.apidocs-head {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem 1.5rem;
  padding-bottom: 0.95rem;
  border-bottom: 1px solid hsl(var(--border));
}

.apidocs-head-copy {
  min-width: 0;
  max-width: 52rem;
}

.apidocs-eyebrow {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  font-weight: 500;
  letter-spacing: 0.14em;
  line-height: 1.4;
  text-transform: uppercase;
}

.apidocs-head h1 {
  margin: 0.25rem 0 0;
  color: hsl(var(--foreground));
  font-size: 1.5rem;
  font-weight: 650;
  letter-spacing: -0.015em;
  line-height: 1.2;
}

.apidocs-lede {
  margin: 0.45rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.78rem;
  line-height: 1.65;
}

.apidocs-head-side {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}

.apidocs-version {
  display: inline-flex;
  min-height: 2rem;
  align-items: center;
  padding: 0 0.65rem;
  border: 1px solid hsl(var(--border));
  border-radius: 0.375rem;
  background: hsl(var(--muted) / 0.55);
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.apidocs-btn-icon {
  margin-right: 0.3rem;
  font-size: 0.85rem;
}

.apidocs-error {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.65rem;
  padding: 0.7rem 0.8rem;
  border: 1px solid hsl(var(--destructive) / 0.35);
  border-radius: 0.4rem;
  background: hsl(var(--destructive) / 0.06);
}

.apidocs-error-title {
  margin: 0;
  color: hsl(var(--destructive));
  font-size: 0.78rem;
  font-weight: 600;
}

.apidocs-error-text {
  margin: 0.2rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.68rem;
  overflow-wrap: anywhere;
}

.apidocs-loading {
  display: flex;
  flex-direction: column;
  gap: 0.55rem;
  padding: 1.5rem 0.25rem;
}

.apidocs-loading p {
  margin: 0.35rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.72rem;
}

.apidocs-skeleton {
  display: block;
  width: 100%;
  height: 1.7rem;
  border-radius: 0.3rem;
  background: hsl(var(--muted));
  animation: apidocs-pulse 1.4s ease-in-out infinite;
}

.apidocs-skeleton--wide { width: 42%; }
.apidocs-skeleton--short { width: 65%; }

@keyframes apidocs-pulse {
  0%, 100% { opacity: 0.55; }
  50% { opacity: 1; }
}

.apidocs-metrics {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  overflow: hidden;
  border: 1px solid hsl(var(--border));
  border-radius: 0.45rem;
  background: hsl(var(--background));
}

.apidocs-metric {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.25rem;
  padding: 0.55rem 0.75rem;
  border-right: 1px solid hsl(var(--border));
}

.apidocs-metric:last-child { border-right: 0; }

.apidocs-metric-label {
  color: hsl(var(--muted-foreground));
  font-size: 0.625rem;
  line-height: 1.35;
}

.apidocs-metric-value {
  color: hsl(var(--foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 1.05rem;
  font-weight: 600;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.apidocs-metric-value small {
  color: hsl(var(--muted-foreground));
  font-size: 0.72rem;
  font-weight: 500;
}

.apidocs-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.55rem;
}

.apidocs-search {
  display: flex;
  min-width: 13rem;
  min-height: 2.1rem;
  flex: 1 1 20rem;
  align-items: center;
  gap: 0.45rem;
  padding: 0 0.6rem;
  border: 1px solid hsl(var(--input));
  border-radius: 0.4rem;
  background: hsl(var(--background));
}

.apidocs-search:focus-within {
  border-color: hsl(var(--ring));
  box-shadow: 0 0 0 2px hsl(var(--ring) / 0.18);
}

.apidocs-search-icon {
  flex: none;
  color: hsl(var(--muted-foreground));
  font-size: 0.9rem;
}

.apidocs-search input {
  min-width: 0;
  flex: 1;
  border: 0;
  outline: 0;
  background: transparent;
  color: hsl(var(--foreground));
  font-size: 0.75rem;
  line-height: 1.4;
  padding: 0.45rem 0;
}

.apidocs-search input::placeholder { color: hsl(var(--muted-foreground) / 0.85); }

.apidocs-search-clear {
  display: inline-flex;
  flex: none;
  width: 1.55rem;
  height: 1.55rem;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 0.25rem;
  background: transparent;
  color: hsl(var(--muted-foreground));
  cursor: pointer;
}

.apidocs-search-clear:hover { background: hsl(var(--muted)); color: hsl(var(--foreground)); }

.apidocs-method-tabs {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.15rem;
}

.apidocs-method-tab {
  display: inline-flex;
  min-height: 2.1rem;
  align-items: center;
  gap: 0.25rem;
  padding: 0 0.5rem;
  border: 1px solid transparent;
  border-radius: 0.35rem;
  background: transparent;
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  font-weight: 600;
  letter-spacing: 0.02em;
  cursor: pointer;
  white-space: nowrap;
}

.apidocs-method-tab span {
  color: hsl(var(--muted-foreground) / 0.8);
  font-size: 0.5625rem;
  font-weight: 500;
}

.apidocs-method-tab:hover { background: hsl(var(--muted)); color: hsl(var(--foreground)); }

.apidocs-method-tab.is-active {
  border-color: hsl(var(--foreground) / 0.85);
  background: hsl(var(--foreground));
  color: hsl(var(--background));
}

.apidocs-method-tab.is-active span { color: hsl(var(--background) / 0.7); }

.apidocs-group-select {
  display: inline-flex;
  min-height: 2.1rem;
  align-items: center;
  gap: 0.4rem;
  color: hsl(var(--muted-foreground));
  font-size: 0.625rem;
  white-space: nowrap;
}

.apidocs-group-select select {
  min-height: 2.1rem;
  max-width: 13rem;
  border: 1px solid hsl(var(--input));
  border-radius: 0.4rem;
  background: hsl(var(--background));
  color: hsl(var(--foreground));
  font-size: 0.7rem;
  padding: 0 0.45rem;
  outline: 0;
}

.apidocs-group-select select:focus-visible { border-color: hsl(var(--ring)); }

.apidocs-workspace {
  display: grid;
  grid-template-columns: minmax(15rem, 19.5rem) minmax(0, 1fr);
  align-items: start;
  gap: 0.9rem;
}

.apidocs-index {
  min-width: 0;
  overflow: hidden;
  border: 1px solid hsl(var(--border));
  border-radius: 0.45rem;
  background: hsl(var(--background));
}

.apidocs-index-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0.5rem 0.65rem;
  border-bottom: 1px solid hsl(var(--border));
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.6rem;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.apidocs-list {
  display: flex;
  max-height: min(68vh, 47rem);
  flex-direction: column;
  gap: 1px;
  overflow: auto;
  padding: 0.25rem;
}

.apidocs-list-item {
  display: flex;
  width: 100%;
  min-height: 2.65rem;
  align-items: flex-start;
  gap: 0.45rem;
  padding: 0.45rem 0.5rem;
  border: 0;
  border-left: 2px solid transparent;
  border-radius: 0.25rem;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.apidocs-list-item:hover { background: hsl(var(--muted) / 0.75); }

.apidocs-list-item.is-active {
  border-left-color: hsl(var(--primary));
  background: hsl(var(--accent));
}

.apidocs-list-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.15rem;
}

.apidocs-list-copy code {
  color: hsl(var(--foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.65rem;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.apidocs-list-copy small {
  overflow: hidden;
  color: hsl(var(--muted-foreground));
  font-size: 0.625rem;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.method-badge {
  display: inline-flex;
  min-width: 2.3rem;
  flex: none;
  align-items: center;
  justify-content: center;
  padding: 0.14rem 0.25rem;
  border: 1px solid transparent;
  border-radius: 0.22rem;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.5625rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  line-height: 1.45;
}

.method-badge--lg {
  min-width: 3.4rem;
  padding: 0.3rem 0.45rem;
  font-size: 0.66rem;
}

.method-badge[data-method="GET"] {
  border-color: hsl(var(--tone-success-border, 162 68% 30%) / 0.28);
  background: hsl(var(--tone-success-bg, 152 50% 94%));
  color: hsl(var(--tone-success-foreground, 162 72% 21%));
}

.method-badge[data-method="POST"] {
  border-color: hsl(var(--tone-info-border, 221 60% 44%) / 0.28);
  background: hsl(var(--tone-info-bg, 221 85% 96%));
  color: hsl(var(--tone-info-foreground, 223 62% 31%));
}

.method-badge[data-method="PUT"],
.method-badge[data-method="PATCH"] {
  border-color: hsl(var(--tone-warning-border, 30 80% 38%) / 0.28);
  background: hsl(var(--tone-warning-bg, 42 88% 93%));
  color: hsl(var(--tone-warning-foreground, 28 76% 26%));
}

.method-badge[data-method="DELETE"] {
  border-color: hsl(var(--tone-error-border, 3 68% 43%) / 0.28);
  background: hsl(var(--tone-error-bg, 5 82% 96%));
  color: hsl(var(--tone-error-foreground, 4 64% 30%));
}

.apidocs-detail {
  min-width: 0;
  overflow: hidden;
  border: 1px solid hsl(var(--border));
  border-radius: 0.45rem;
  background: hsl(var(--card));
}

.apidocs-detail-head {
  display: flex;
  align-items: flex-start;
  gap: 0.65rem;
  padding: 0.9rem 0.95rem 0.75rem;
  border-bottom: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.28);
}

.apidocs-detail-title { min-width: 0; }

.apidocs-detail-title h2 {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 1.05rem;
  font-weight: 650;
  letter-spacing: -0.01em;
  line-height: 1.3;
}

.apidocs-path-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem 0.5rem;
  margin-top: 0.25rem;
}

.apidocs-path {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.72rem;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.apidocs-copy-inline {
  display: inline-flex;
  flex: none;
  align-items: center;
  gap: 0.22rem;
  min-height: 1.55rem;
  padding: 0.1rem 0.35rem;
  border: 1px solid hsl(var(--border));
  border-radius: 0.25rem;
  background: hsl(var(--background));
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
  cursor: pointer;
  white-space: nowrap;
}

.apidocs-copy-inline:hover {
  border-color: hsl(var(--foreground) / 0.25);
  color: hsl(var(--foreground));
}

.apidocs-copy-inline :deep(svg) { font-size: 0.7rem; }

.apidocs-detail-body {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.85rem;
  padding: 0.9rem 0.95rem 1rem;
}

.apidocs-summary {
  margin: 0;
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  letter-spacing: 0.02em;
}

.apidocs-description {
  margin: 0;
  color: hsl(var(--foreground) / 0.86);
  font-size: 0.78rem;
  line-height: 1.65;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.apidocs-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  overflow: hidden;
  border: 1px solid hsl(var(--border));
  border-radius: 0.4rem;
}

.apidocs-fact {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 0.18rem;
  padding: 0.45rem 0.6rem;
  border-right: 1px solid hsl(var(--border));
}

.apidocs-fact:last-child { border-right: 0; }

.apidocs-fact span {
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
}

.apidocs-fact strong {
  overflow-wrap: anywhere;
  color: hsl(var(--foreground));
  font-size: 0.7rem;
  font-weight: 600;
  line-height: 1.4;
}

.apidocs-auth {
  padding: 0.55rem 0.65rem;
  border: 1px solid hsl(var(--border));
  border-left: 2px solid hsl(var(--primary));
  border-radius: 0.35rem;
  background: hsl(var(--accent) / 0.35);
}

.apidocs-auth-top {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.35rem;
}

.apidocs-auth-top strong {
  color: hsl(var(--foreground));
  font-size: 0.72rem;
  font-weight: 600;
}

.apidocs-section-kicker {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.575rem;
  letter-spacing: 0.1em;
}

.apidocs-auth p {
  margin: 0.25rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.68rem;
  line-height: 1.55;
}

.apidocs-auth-code {
  display: inline-block;
  margin-top: 0.35rem;
  color: hsl(var(--foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  overflow-wrap: anywhere;
}

.doc-section { min-width: 0; }

.section-head {
  display: flex;
  align-items: baseline;
  gap: 0.45rem;
}

.section-head--split {
  justify-content: space-between;
}

.section-head h3 {
  margin: 0;
  color: hsl(var(--foreground));
  font-size: 0.78rem;
  font-weight: 650;
  letter-spacing: 0.005em;
}

.section-count {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.6rem;
}

.table-wrap {
  margin-top: 0.4rem;
  overflow-x: auto;
  border: 1px solid hsl(var(--border));
  border-radius: 0.4rem;
}

.table-wrap table {
  width: 100%;
  min-width: 36rem;
  border-collapse: collapse;
  font-size: 0.68rem;
  line-height: 1.5;
}

.table-wrap th {
  padding: 0.42rem 0.55rem;
  border-bottom: 1px solid hsl(var(--border));
  background: hsl(var(--muted) / 0.45);
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.575rem;
  font-weight: 500;
  letter-spacing: 0.05em;
  text-align: left;
  white-space: nowrap;
}

.table-wrap td {
  padding: 0.45rem 0.55rem;
  border-top: 1px solid hsl(var(--border) / 0.7);
  color: hsl(var(--foreground) / 0.82);
  vertical-align: top;
}

.table-wrap tbody tr:first-child td { border-top: 0; }

.param-name {
  color: hsl(var(--foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.65rem;
  overflow-wrap: anywhere;
}

.param-desc {
  min-width: 11rem;
  color: hsl(var(--foreground) / 0.78);
  overflow-wrap: anywhere;
}

.param-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.15rem 0.5rem;
  margin-top: 0.2rem;
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
}

.param-meta code,
.apidocs-hint code {
  font-family: var(--font-mono, ui-monospace, monospace);
  overflow-wrap: anywhere;
}

.type-text {
  color: hsl(var(--muted-foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.625rem;
  overflow-wrap: anywhere;
}

.required-mark,
.optional-mark {
  font-size: 0.6rem;
  white-space: nowrap;
}

.required-mark { color: hsl(var(--tone-error-foreground, 4 64% 30%)); }
.optional-mark { color: hsl(var(--muted-foreground)); }

.apidocs-content-types {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem 0.45rem;
  margin-top: 0.4rem;
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
}

.apidocs-content-types code {
  padding: 0.12rem 0.35rem;
  border: 1px solid hsl(var(--border));
  border-radius: 0.22rem;
  background: hsl(var(--muted) / 0.5);
  color: hsl(var(--foreground) / 0.85);
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.62rem;
}

.apidocs-body-note {
  margin: 0.35rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.65rem;
  line-height: 1.55;
}

.apidocs-example { margin-top: 0.55rem; }

.example-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  margin-bottom: 0.25rem;
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
}

.pre-block {
  margin: 0;
  padding: 0.65rem 0.75rem;
  overflow: auto;
  border: 1px solid rgb(255 255 255 / 0.08);
  border-radius: 0.35rem;
  background: hsl(var(--side-bg, 222 47% 11%));
  color: hsl(var(--side-fg, 210 40% 96%));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.64rem;
  line-height: 1.6;
  tab-size: 2;
  white-space: pre;
}

.curl-block { max-height: 22rem; }

.apidocs-no-body {
  margin: 0.4rem 0 0;
  padding: 0.55rem 0.65rem;
  border: 1px dashed hsl(var(--border));
  border-radius: 0.35rem;
  color: hsl(var(--muted-foreground));
  font-size: 0.68rem;
  line-height: 1.6;
}

.status-code {
  display: inline-flex;
  min-width: 2.4rem;
  justify-content: center;
  padding: 0.1rem 0.25rem;
  border-radius: 0.22rem;
  background: hsl(var(--muted));
  color: hsl(var(--foreground));
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 0.62rem;
  font-weight: 600;
}

.status-code[data-status^="2"] {
  background: hsl(var(--tone-success-bg, 152 50% 94%));
  color: hsl(var(--tone-success-foreground, 162 72% 21%));
}

.status-code[data-status^="4"],
.status-code[data-status^="5"] {
  background: hsl(var(--tone-error-bg, 5 82% 96%));
  color: hsl(var(--tone-error-foreground, 4 64% 30%));
}

.apidocs-notes {
  margin: 0.4rem 0 0;
  padding-left: 1.05rem;
  color: hsl(var(--foreground) / 0.8);
  font-size: 0.68rem;
  line-height: 1.7;
}

.apidocs-notes li + li { margin-top: 0.15rem; }

.apidocs-hint {
  margin: 0.4rem 0 0;
  color: hsl(var(--muted-foreground));
  font-size: 0.6rem;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.apidocs-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.35rem;
  padding: 2.1rem 1rem;
  border: 1px dashed hsl(var(--border));
  border-radius: 0.45rem;
  color: hsl(var(--muted-foreground));
  text-align: center;
}

.apidocs-empty :deep(svg) { font-size: 1.35rem; }
.apidocs-empty p { margin: 0; color: hsl(var(--foreground)); font-size: 0.8rem; font-weight: 600; }
.apidocs-empty span { font-size: 0.68rem; }

@media (max-width: 1100px) {
  .apidocs-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .apidocs-metric:nth-child(2) { border-right: 0; }
  .apidocs-metric:nth-child(-n + 2) { border-bottom: 1px solid hsl(var(--border)); }
}

@media (max-width: 960px) {
  .apidocs-workspace { grid-template-columns: minmax(0, 1fr); }
  .apidocs-list { max-height: 17rem; }
  .apidocs-facts { grid-template-columns: minmax(0, 1fr); }
  .apidocs-fact { border-right: 0; border-bottom: 1px solid hsl(var(--border)); }
  .apidocs-fact:last-child { border-bottom: 0; }
}

@media (max-width: 600px) {
  .apidocs-head h1 { font-size: 1.3rem; }
  .apidocs-head-side { width: 100%; justify-content: space-between; }
  .apidocs-search { flex-basis: 100%; }
  .apidocs-detail-head { padding: 0.75rem; }
  .apidocs-detail-body { padding: 0.75rem; }
  .apidocs-metric { padding: 0.45rem 0.55rem; }
}

@media (prefers-reduced-motion: reduce) {
  .apidocs-skeleton { animation: none; }
}
</style>
