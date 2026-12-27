<template>
  <ModalShell
    :open="open"
    aria-label="同步官方价格"
    :z-index="130"
    close-on-backdrop
    scrollable
    :close-on-escape="!applying"
    max-width="min(78rem, calc(100vw - 1.5rem))"
    @close="requestClose"
  >
    <ModalHeader
      title="同步官方价格"
      subtitle="先预览，再显式选择，最后二次确认写入；预览本身不会修改数据。"
      :close-disabled="applying"
      :bordered="false"
      compact
      @close="requestClose"
    />
    <ModalBody class="space-y-3">
      <CalloutBox tone="info" size="sm">
        <div class="space-y-1 text-xs leading-5">
          <p class="font-medium text-foreground">三步完成同步</p>
          <p>① 选择数据源并确认汇率 / 加价 → ② 「获取预览」只读取源数据与当前价格 / 资料 → ③ 手动勾选模型，点「应用到所选」后再确认写入。</p>
          <p>预览不写库，只有 apply 接口会写入。默认不勾选任何模型；人工锁定（manual_locked）项需显式开启「覆盖人工价」才可选择。</p>
        </div>
      </CalloutBox>

      <CalloutBox v-if="settingsError" tone="error" size="sm">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <span class="min-w-0 break-words">读取同步设置失败：{{ settingsError }}</span>
          <Button size="xs" variant="outline" :disabled="settingsLoading" @click="loadSettings">重试读取设置</Button>
        </div>
      </CalloutBox>

      <div
        v-if="settingsLoading && !settings"
        class="rounded-xl border border-border bg-card px-3 py-4 text-center text-xs text-muted-foreground"
      >
        正在读取同步设置（汇率 / 加价 / 数据源）…
      </div>

      <template v-if="settings">
        <section class="rounded-xl border border-border bg-card p-3">
          <h3 class="text-sm font-semibold text-foreground">1. 数据源与换算参数</h3>
          <div class="mt-2 grid gap-3 lg:grid-cols-2">
            <div class="min-w-0 space-y-2">
              <ConsoleSegmentedTabs v-model="activeSource" :options="sourceOptions" aria-label="同步数据源" />
              <p v-if="currentSourceSetting" class="text-[11px] leading-5 text-muted-foreground">
                {{ currentSourceSetting.note || '—' }}
              </p>
              <p v-if="currentSourceSetting?.url" class="flex items-start gap-1 break-all text-[11px] leading-5 text-muted-foreground">
                <span class="shrink-0">数据源地址：</span>
                <a
                  v-if="safeHttpUrl(currentSourceSetting.url)"
                  :href="safeHttpUrl(currentSourceSetting.url)"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="break-all text-primary underline underline-offset-2"
                >{{ currentSourceSetting.url }}</a>
                <span v-else>{{ currentSourceSetting.url }}</span>
              </p>
              <p class="text-[11px] leading-5 text-muted-foreground">
                LiteLLM：同步 USD 价格并换算为人民币；models.dev：只补简介 / 上下文 / 模型类型，不改价格。
              </p>
            </div>
            <div class="min-w-0 space-y-2">
              <div class="grid gap-2 sm:grid-cols-2">
                <FormField label="汇率（USD→CNY）" hint="仅 LiteLLM 价格使用；0 < 汇率 ≤ 100。">
                  <Input
                    v-model="fxRateInput"
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    block
                    :disabled="isModelsDev || applying || previewLoading"
                    aria-label="汇率（USD→CNY）"
                  />
                </FormField>
                <FormField label="加价倍率（×）" :hint="markupHint">
                  <Input
                    v-model="markupInput"
                    type="number"
                    min="0"
                    max="10"
                    step="0.01"
                    block
                    :disabled="isModelsDev || applying || previewLoading"
                    aria-label="加价倍率（×）"
                  />
                </FormField>
              </div>
              <p class="text-[11px] leading-5 text-muted-foreground">
                换算：建议价 = USD 源价 × 汇率 × 加价倍率，向上取整到「分」。1 倍 = markup_bp 10000（不加价）；1.25 倍 = 12500（+25%）。
                <template v-if="isModelsDev"> models.dev 不参与换算。</template>
              </p>
              <p class="text-[11px] leading-5 text-muted-foreground">
                服务端设置：汇率 {{ settings.fx_rate }}（{{ paramSourceLabel(settings.fx_rate_source) }}） · 加价 {{ settings.markup_bp }} bp = ×{{ formatMarkupFactor(settings.markup_bp) }}（{{ paramSourceLabel(settings.markup_bp_source) }}）。
                <template v-if="settings.cache_ttl_seconds !== undefined">缓存 {{ settings.cache_ttl_seconds }} 秒 · </template>
                <template v-if="settings.timeout_seconds !== undefined">抓取超时 {{ settings.timeout_seconds }} 秒 · </template>
                <template v-if="settings.run_ttl_seconds !== undefined">预览有效期约 {{ settings.run_ttl_seconds }} 秒。</template>
              </p>
              <p v-if="paramsError" class="text-[11px] text-[hsl(var(--destructive))]" role="alert">{{ paramsError }}</p>
            </div>
          </div>
          <div class="mt-3 flex flex-wrap items-center gap-2">
            <Checkbox :model-value="refresh" :disabled="previewLoading || applying" @update:model-value="refresh = Boolean($event)">
              忽略缓存，重新抓取源（refresh）
            </Checkbox>
            <Button
              size="sm"
              variant="primary"
              :disabled="previewLoading || applying || Boolean(paramsError)"
              @click="runPreview"
            >
              {{ previewLoading && !preview ? '正在获取预览…' : (preview ? '重新获取预览' : '获取预览') }}
            </Button>
            <span class="text-[11px] text-muted-foreground">获取预览只调用 preview 接口，不写入价格 / 资料。</span>
          </div>
        </section>

        <section class="space-y-2">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-semibold text-foreground">2. 预览结果</h3>
            <span v-if="preview" class="text-[11px] text-muted-foreground">
              预览 ID（run_id）：<code class="break-all font-mono" :title="preview.run_id">{{ preview.run_id }}</code>
            </span>
          </div>

          <CalloutBox v-if="applyResult" :tone="applyResultTone" size="sm">
            <div class="space-y-2">
              <div class="flex flex-wrap items-start justify-between gap-2">
                <p class="text-xs font-medium text-foreground">{{ applyResult.message || `已应用 ${applyResult.applied_count ?? 0} 项` }}</p>
                <Button size="xs" variant="outline" @click="applyResult = null">收起结果</Button>
              </div>
              <div class="flex flex-wrap gap-1.5">
                <StateBadge tone="success" size="xs" shape="rounded">已应用 {{ applyResult.applied_count ?? 0 }}</StateBadge>
                <StateBadge tone="warning" size="xs" shape="rounded">跳过 {{ applyResult.skipped_count ?? 0 }}</StateBadge>
                <StateBadge tone="muted" size="xs" shape="rounded">已应用过 {{ applyResult.already_applied_count ?? 0 }}</StateBadge>
                <StateBadge :tone="(applyResult.failed_count ?? 0) > 0 ? 'danger' : 'muted'" size="xs" shape="rounded">
                  失败 {{ applyResult.failed_count ?? 0 }}
                </StateBadge>
              </div>
              <p v-if="applyResult.applied?.length" class="break-words text-[11px] leading-5">
                <span class="text-muted-foreground">已应用：</span>
                <span class="font-mono text-foreground">{{ applyResult.applied.map(row => row.model).join('、') }}</span>
              </p>
              <p v-if="applyResult.already_applied?.length" class="break-words text-[11px] leading-5">
                <span class="text-muted-foreground">已应用过（同一 run 幂等，未重复写入）：</span>
                <span class="font-mono text-foreground">{{ applyResult.already_applied.join('、') }}</span>
              </p>
              <p v-if="applyResult.skipped?.length" class="break-words text-[11px] leading-5">
                <span class="text-muted-foreground">跳过：</span>
                <span class="text-foreground">{{ applyResult.skipped.map(row => `${row.model}（${skipReasonLabel(row.reason)}）`).join('、') }}</span>
              </p>
              <p v-if="applyResult.failed?.length" class="break-words text-[11px] leading-5">
                <span class="text-muted-foreground">失败：</span>
                <span class="text-foreground">{{ applyResult.failed.map(row => `${row.model}（${row.error || '未知错误'}）`).join('、') }}</span>
              </p>
            </div>
          </CalloutBox>

          <CalloutBox v-if="applyError" tone="error" size="sm">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="min-w-0 break-words">
                {{ runExpired ? '预览已过期：' : '应用失败：' }}{{ applyError }}
                <template v-if="runExpired"> 请重新获取预览后再应用。</template>
              </span>
              <Button
                v-if="runExpired"
                size="xs"
                variant="outline"
                :disabled="previewLoading || applying"
                @click="runPreview"
              >重新获取预览</Button>
            </div>
          </CalloutBox>

          <CalloutBox v-if="previewLoading && preview" tone="neutral" size="sm">
            <div class="flex items-center gap-2 text-xs text-muted-foreground">
              <span class="inline-block h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden="true"></span>
              正在刷新预览状态…
            </div>
          </CalloutBox>

          <CalloutBox v-if="previewLoading && !preview" tone="neutral" size="sm">
            <div class="flex items-center gap-2 text-xs text-muted-foreground">
              <span class="inline-block h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden="true"></span>
              正在获取 {{ sourceLabel(activeSource) }} 预览…（未写入任何数据）
            </div>
          </CalloutBox>
          <CalloutBox v-else-if="previewError && !preview" tone="error" size="sm">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="min-w-0 break-words">获取预览失败：{{ previewError }}</span>
              <Button
                size="xs"
                variant="outline"
                :disabled="previewLoading || applying || Boolean(paramsError)"
                @click="runPreview"
              >重试预览</Button>
            </div>
          </CalloutBox>
          <div
            v-else-if="!preview"
            class="rounded-xl border border-dashed border-border bg-muted/20 px-3 py-5 text-center text-xs text-muted-foreground"
          >
            尚未获取预览。点击上方「获取预览」读取建议值；预览不会写入价格或资料。
          </div>

          <template v-else>
            <CalloutBox v-if="previewOutdated" tone="warning" size="sm">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span>预览参数或数据源已变更，当前 run 仍基于旧参数。请重新获取预览后再应用。</span>
                <Button size="xs" variant="outline" :disabled="previewLoading || applying" @click="runPreview">
                  按当前参数重新预览
                </Button>
              </div>
            </CalloutBox>

            <div class="rounded-xl border border-border bg-muted/20 px-3 py-2 text-[11px] leading-5 text-muted-foreground">
              <div class="grid gap-x-4 gap-y-1 sm:grid-cols-2 xl:grid-cols-3">
                <p class="break-all">
                  数据源：<span class="font-medium text-foreground">{{ sourceLabel(preview.source) }}</span>
                  <template v-if="preview.source_url">
                    ·
                    <a
                      v-if="safeHttpUrl(preview.source_url)"
                      :href="safeHttpUrl(preview.source_url)"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="text-primary underline underline-offset-2"
                    >打开源地址</a>
                    <span v-else>{{ preview.source_url }}</span>
                  </template>
                </p>
                <p class="break-all">
                  源 SHA-256：<code class="font-mono text-foreground" :title="preview.source_sha256 || ''">{{ shortSha }}</code>
                </p>
                <p>
                  源更新时间：<span class="text-foreground">{{ formatDateTime(preview.source_updated_at) }}</span>
                  <template v-if="preview.source_updated_at_estimated">（源未提供，按抓取时间估算）</template>
                </p>
                <p>抓取时间：<span class="text-foreground">{{ formatDateTime(preview.fetched_at) }}</span></p>
                <p class="break-all">
                  预览 ID：<code class="font-mono text-foreground">{{ preview.run_id }}</code>
                </p>
                <p v-if="previewSource === 'litellm'">
                  本次参数：汇率 {{ preview.fx_rate ?? '—' }} · 加价 {{ preview.markup_bp ?? '—' }} bp（×{{ formatMarkupFactor(preview.markup_bp) }}）
                </p>
                <p v-else>models.dev 只同步模型资料，不改价格。</p>
              </div>
            </div>

            <div class="flex flex-wrap items-center gap-1.5">
              <StateBadge
                v-for="chip in summaryChips"
                :key="chip.label"
                :tone="chip.tone"
                size="xs"
                shape="rounded"
              >{{ chip.label }} {{ chip.value }}</StateBadge>
            </div>

            <div class="flex flex-wrap items-center gap-2">
              <Input
                v-model="itemQuery"
                block
                root-class="min-w-[13rem] flex-1 sm:max-w-[18rem]"
                placeholder="搜索模型 / 来源 ID / 说明 / 警告"
                aria-label="搜索预览模型"
              />
              <select
                v-model="itemFilter"
                class="h-9 rounded-lg border border-border bg-card px-2 text-xs text-foreground outline-none focus:border-primary"
                aria-label="筛选预览项"
              >
                <option value="all">全部（{{ itemCounts.all }}）</option>
                <option value="available">可应用（{{ itemCounts.available }}）</option>
                <option value="locked">人工锁定（{{ itemCounts.locked }}）</option>
                <option value="conflict">人工冲突（{{ itemCounts.conflict }}）</option>
                <option value="flagged">有警告/标记（{{ itemCounts.flagged }}）</option>
              </select>
              <Button
                size="xs"
                variant="outline"
                :disabled="previewLoading || applying || selectableFiltered.length === 0"
                @click="selectApplicable"
              >全选可应用（{{ selectableFiltered.length }}）</Button>
              <Button size="xs" variant="outline" :disabled="previewLoading || applying || selectedCount === 0" @click="clearSelection">
                清除选择
              </Button>
            </div>

            <div class="rounded-xl border border-border bg-card px-3 py-2">
              <Checkbox
                :model-value="overrideManual"
                :disabled="previewLoading || applying || previewLockedCount === 0"
                @update:model-value="overrideManual = Boolean($event)"
              >覆盖人工价（仅对已勾选的人工锁定行生效）</Checkbox>
              <p class="mt-1 text-[11px] leading-5 text-muted-foreground">
                人工锁定（manual_locked）表示后台已有手工价格 / 模型资料（{{ previewLockedCount }} 项）。未开启时锁定行置灰且不可勾选；后端 apply 也会重查 live 锁，并跳过预览后才出现的锁定项。
              </p>
              <p v-if="previewLockedCount === 0" class="text-[11px] leading-5 text-muted-foreground">本次预览没有人工锁定项。</p>
              <p v-else-if="!overrideManual" class="text-[11px] leading-5 text-muted-foreground">
                如需覆盖，请勾选上面的「覆盖人工价」；也可以保持现状，只应用未锁定项。
              </p>
              <CalloutBox v-if="overrideManual && previewLockedCount > 0" tone="warning" size="sm" class="mt-2">
                已开启人工价覆盖：已勾选的人工锁定项会被预览建议值覆盖。应用成功后，本次写入的模型会标记为人工锁定（manual_locked）。
              </CalloutBox>
              <p v-else class="mt-1 text-[11px] leading-5 text-muted-foreground">
                提醒：应用成功后，本次写入的模型价格 / 资料会被标记为人工锁定（manual_locked）；后续再次同步需显式勾选「覆盖人工价」。
              </p>
            </div>

            <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-muted-foreground">
              <span>显示 {{ filteredItems.length }} / {{ previewItems.length }} 个模型</span>
              <span>· 已选 {{ selectedCount }} 项{{ selectedLockedCount ? `（其中人工锁定 ${selectedLockedCount} 项）` : '' }}</span>
              <span v-if="previewOutdated">· 参数已变更，请重新预览</span>
            </div>

            <TableShell
              size="sm"
              hover-rows
              scroll-mode="page"
              scroll-class="overflow-x-auto"
              :show-empty="filteredItems.length === 0"
              :empty-colspan="6"
              :empty-title="previewItems.length === 0 ? '没有可预览的模型' : '没有符合筛选的预览项'"
              :empty-description="previewItems.length === 0 ? '数据源没有匹配到本地模型（本地模型来自价格表、模型目录、渠道与资料）。可查看下方未匹配列表或切换数据源。' : '清空搜索词或切换筛选条件后再试。'"
              table-class="w-full min-w-[1080px] table-fixed text-left text-xs"
              head-class="normal-case tracking-normal"
            >
              <template #colgroup>
                <col class="w-[3%]" />
                <col class="w-[22%]" />
                <col class="w-[16%]" />
                <col class="w-[18%]" />
                <col class="w-[28%]" />
                <col class="w-[13%]" />
              </template>
              <template #head>
                <tr>
                  <th class="px-2 py-2" aria-label="选择"></th>
                  <th class="px-2 py-2">模型 / 匹配</th>
                  <th class="py-2 pr-2">当前</th>
                  <th class="py-2 pr-2">建议</th>
                  <th class="py-2 pr-2">说明 / flags / warnings</th>
                  <th class="py-2 pr-2">来源</th>
                </tr>
              </template>

              <template v-for="item in filteredItems" :key="item.model">
                <tr
                  class="border-t border-border align-top"
                  :class="isLocked(item) && !overrideManual ? 'opacity-60' : ''"
                  :data-model="item.model"
                  :aria-selected="isSelected(item.model)"
                >
                  <td class="py-2.5 pl-2 pr-1 align-top">
                    <Checkbox
                      :model-value="isSelected(item.model)"
                      :disabled="previewLoading || applying || (isLocked(item) && !overrideManual)"
                      :aria-label="`选择 ${item.model}`"
                      @update:model-value="toggleSelection(item.model, Boolean($event))"
                    />
                  </td>
                  <td class="px-2 py-2.5 align-top">
                    <div class="flex min-w-0 flex-col gap-1">
                      <div class="flex flex-wrap items-center gap-1.5">
                        <span class="break-all text-xs font-semibold text-foreground">{{ item.model }}</span>
                        <StateBadge v-if="isLocked(item)" tone="warning" size="xs" shape="rounded">人工锁定</StateBadge>
                        <StateBadge v-if="itemConflict(item)" tone="danger" size="xs" shape="rounded">人工冲突</StateBadge>
                        <StateBadge v-if="needsReview(item)" tone="info" size="xs" shape="rounded">需核对</StateBadge>
                      </div>
                      <span class="break-all font-mono text-[10px] text-muted-foreground">{{ item.source_model_id || '—' }}</span>
                      <div class="flex flex-wrap items-center gap-1">
                        <StateBadge tone="muted" size="xs" shape="rounded">{{ matchTypeLabel(item.match_type) }}</StateBadge>
                        <StateBadge :tone="confidenceTone(item.confidence)" size="xs" shape="rounded">{{ confidenceLabel(item.confidence) }}</StateBadge>
                      </div>
                      <div v-if="flagList(item).length" class="flex flex-wrap gap-1">
                        <StateBadge
                          v-for="flag in flagList(item)"
                          :key="flag.label"
                          :tone="flag.tone"
                          size="xs"
                          shape="rounded"
                        >{{ flag.label }}</StateBadge>
                      </div>
                      <button
                        type="button"
                        class="w-fit text-[11px] text-primary underline underline-offset-2"
                        :aria-expanded="expandedModel === item.model"
                        @click="toggleExpanded(item.model)"
                      >{{ expandedModel === item.model ? '收起详情' : '展开详情' }}</button>
                    </div>
                  </td>
                  <td class="py-2.5 pr-2 align-top">
                    <template v-if="previewSource === 'litellm'">
                      <template v-if="item.current?.exists && item.current?.unit && item.current?.price_cents !== undefined">
                        <p class="break-words font-mono text-[11px] text-foreground">{{ formatUnitPrice(item.current.price_cents, item.current.unit) }}</p>
                        <p class="mt-0.5 text-[10px] text-muted-foreground">当前价 · {{ item.current.enabled === false ? '已下架' : '已上架' }}</p>
                      </template>
                      <span v-else class="text-[11px] text-muted-foreground">未定价（无价格行）</span>
                    </template>
                    <template v-else>
                      <p class="text-[11px] leading-5 text-foreground" :title="item.current?.description || ''">
                        <span class="text-muted-foreground">简介：</span>{{ shortText(item.current?.description, 46) }}
                      </p>
                      <p class="text-[11px] leading-5 text-foreground">
                        <span class="text-muted-foreground">上下文：</span>{{ item.current?.context_length || '—' }}
                      </p>
                      <p class="text-[11px] leading-5 text-foreground">
                        <span class="text-muted-foreground">类型：</span>{{ kindLabel(item.current?.kind) }}
                      </p>
                    </template>
                  </td>
                  <td class="py-2.5 pr-2 align-top">
                    <template v-if="previewSource === 'litellm'">
                      <p v-if="item.suggested?.price_cents !== undefined && item.suggested?.unit" class="break-words font-mono text-[11px] text-foreground">
                        {{ formatUnitPrice(item.suggested.price_cents, item.suggested.unit) }}
                      </p>
                      <p v-else class="text-[11px] text-muted-foreground">无价格建议</p>
                      <p v-if="usdBasisLabel(item)" class="mt-0.5 break-words text-[10px] text-muted-foreground">{{ usdBasisLabel(item) }}</p>
                    </template>
                    <template v-else>
                      <p class="text-[11px] leading-5 text-foreground" :title="item.suggested?.description || ''">
                        <span class="text-muted-foreground">简介：</span>{{ shortText(item.suggested?.description, 58) }}
                      </p>
                      <p class="text-[11px] leading-5 text-foreground">
                        <span class="text-muted-foreground">上下文：</span>{{ item.suggested?.context_length || '—' }}
                      </p>
                      <p class="text-[11px] leading-5 text-foreground">
                        <span class="text-muted-foreground">类型：</span>{{ kindLabel(item.suggested?.kind) }}
                      </p>
                    </template>
                  </td>
                  <td class="py-2.5 pr-2 align-top">
                    <p class="break-words whitespace-pre-line text-[11px] leading-5 text-foreground/85">{{ item.reason || '—' }}</p>
                    <ul v-if="item.warnings?.length" class="mt-1 space-y-0.5 text-[11px] leading-5 text-[hsl(var(--destructive))]">
                      <li v-for="(warning, warningIndex) in item.warnings" :key="warningIndex">⚠ {{ warning }}</li>
                    </ul>
                    <p v-if="itemConflict(item)" class="mt-1 text-[11px] leading-5 text-[hsl(var(--destructive))]">
                      与现有{{ previewSource === 'litellm' ? '价格' : '资料' }}不同{{ conflictFieldsLabel(item) }}；需人工确认。
                    </p>
                  </td>
                  <td class="py-2.5 pr-2 align-top">
                    <a
                      v-if="safeHttpUrl(item.source_url)"
                      :href="safeHttpUrl(item.source_url)"
                      target="_blank"
                      rel="noopener noreferrer"
                      class="break-all text-[11px] text-primary underline underline-offset-2"
                      :title="item.source_url"
                    >来源页</a>
                    <span v-else class="break-all text-[11px] text-muted-foreground">{{ item.source_url || '—' }}</span>
                    <p class="mt-1 break-words text-[10px] text-muted-foreground">{{ item.provider || item.source_provider || '' }}</p>
                  </td>
                </tr>
                <tr v-if="expandedModel === item.model" class="border-t border-border bg-muted/20">
                  <td colspan="6" class="px-3 py-2">
                    <div class="grid gap-2 text-[11px] leading-5 md:grid-cols-2">
                      <div class="min-w-0 space-y-1">
                        <p><span class="text-muted-foreground">本地模型：</span><code class="font-mono">{{ item.model }}</code></p>
                        <p class="break-all"><span class="text-muted-foreground">来源模型 ID：</span><code class="font-mono">{{ item.source_model_id || '—' }}</code></p>
                        <p class="break-all">
                          <span class="text-muted-foreground">来源：</span>{{ sourceLabel(item.source) }} · {{ item.provider || item.source_provider || '—' }} · mode={{ item.mode || '—' }}
                        </p>
                        <p v-if="item.alternatives?.length" class="break-all">
                          <span class="text-muted-foreground">其它候选：</span>{{ item.alternatives.join('、') }}
                        </p>
                        <p v-if="item.deprecation_date"><span class="text-muted-foreground">弃用日期：</span>{{ item.deprecation_date }}</p>
                        <p v-if="item.source_updated_at">
                          <span class="text-muted-foreground">条目更新时间：</span>{{ formatDateTime(item.source_updated_at) }}
                        </p>
                      </div>
                      <div class="min-w-0 space-y-1">
                        <template v-if="previewSource === 'litellm'">
                          <p class="break-words">
                            <span class="text-muted-foreground">建议 USD：</span>{{ usdBasisLabel(item) || '—' }}
                            <template v-if="item.suggested?.input_usd_per_1m != null"> · input ${{ item.suggested.input_usd_per_1m }}/1M</template>
                            <template v-if="item.suggested?.output_usd_per_1m != null"> · output ${{ item.suggested.output_usd_per_1m }}/1M</template>
                          </p>
                          <p><span class="text-muted-foreground">建议上下文：</span>{{ item.suggested?.context_length ?? '—' }}</p>
                          <p><span class="text-muted-foreground">换算：</span>{{ item.reason || '—' }}</p>
                          <p v-if="item.current?.updated_at">
                            <span class="text-muted-foreground">当前价格更新时间：</span>{{ formatDateTime(item.current.updated_at) }}
                          </p>
                        </template>
                        <template v-else>
                          <p><span class="text-muted-foreground">当前简介：</span>{{ item.current?.description || '—' }}</p>
                          <p><span class="text-muted-foreground">建议简介：</span>{{ item.suggested?.description || '—' }}</p>
                          <p>
                            <span class="text-muted-foreground">建议上下文 / 类型：</span>{{ item.suggested?.context_length || '—' }} / {{ kindLabel(item.suggested?.kind) }}
                          </p>
                          <p><span class="text-muted-foreground">原因：</span>{{ item.reason || '—' }}</p>
                          <p v-if="item.current?.updated_at">
                            <span class="text-muted-foreground">当前资料更新时间：</span>{{ formatDateTime(item.current.updated_at) }}
                          </p>
                        </template>
                      </div>
                    </div>
                  </td>
                </tr>
              </template>
            </TableShell>

            <details v-if="unmatchedLocal.length" class="rounded-xl border border-border bg-card px-3 py-2 text-[11px] text-muted-foreground">
              <summary class="cursor-pointer font-medium text-foreground">未匹配的本地模型（{{ unmatchedLocal.length }}）</summary>
              <p class="mt-1">源数据里没有可用建议，本次不会处理：</p>
              <div class="mt-1 flex flex-wrap gap-1">
                <span v-for="model in unmatchedLocal" :key="model" class="rounded-md bg-muted px-1.5 py-0.5 font-mono">{{ model }}</span>
              </div>
            </details>
          </template>
        </section>
      </template>
    </ModalBody>
    <ModalFooter :bordered="false">
      <div class="mr-auto text-[11px] text-muted-foreground">
        已选 <span class="font-medium text-foreground">{{ selectedCount }}</span> 项<template v-if="selectedLockedCount"> · 人工锁定 {{ selectedLockedCount }} 项</template> · 预览不写库，写入需确认
      </div>
      <Button size="sm" variant="outline" :disabled="applying" @click="requestClose">关闭</Button>
      <Button size="sm" variant="primary" :disabled="applyDisabled" :title="applyDisabledReason" @click="askApply">
        应用到所选（{{ selectedCount }}）
      </Button>
    </ModalFooter>
  </ModalShell>

  <ConfirmDialog
    :open="confirmOpen"
    title="确认写入同步结果"
    :message="confirmMessage"
    :confirm-text="`确认写入（${selectedCount}）`"
    cancel-text="取消"
    :close-on-overlay="!applying"
    :close-on-escape="!applying"
    @confirm="onConfirmApply"
    @cancel="confirmOpen = false"
  />
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  Button,
  CalloutBox,
  Checkbox,
  ConfirmDialog,
  FormField,
  Input,
  TableShell,
} from 'nanocat-ui'
import type { SegmentedOption } from 'nanocat-ui'
import ConsoleSegmentedTabs from '@/components/ai/ConsoleSegmentedTabs.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import type {
  AdminModelPriceSyncApplyResult,
  AdminModelPriceSyncItem,
  AdminModelPriceSyncPreview,
  AdminModelPriceSyncPreviewPayload,
  AdminModelPriceSyncSettings,
  ModelPriceSyncSource,
} from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import { formatDateTime, formatUnitPrice } from '@/views/user-center/userCenterFormat'

const props = defineProps<{ open: boolean }>()

const emit = defineEmits<{
  close: []
  applied: [result: AdminModelPriceSyncApplyResult]
}>()

type BadgeTone = 'success' | 'danger' | 'warning' | 'info' | 'muted'

const SOURCE_OPTIONS: SegmentedOption[] = [
  { value: 'litellm', label: 'LiteLLM 价格' },
  { value: 'models.dev', label: 'models.dev 模型介绍' },
]

const KIND_LABELS: Record<string, string> = {
  chat: '对话',
  image: '图像',
  video: '视频',
  embedding: '嵌入',
  audio: '音频',
  other: '其他',
}

const SKIP_REASON_LABELS: Record<string, string> = {
  manual_price_locked: '人工价格已锁定（未开启覆盖人工价）',
  manual_profile_locked: '已有模型资料（未开启覆盖人工价）',
  no_price_suggestion: '没有可用的价格建议',
  no_profile_change: '没有需要写入的资料差异',
}

const PARAM_SOURCE_LABELS: Record<string, string> = {
  default: '服务端默认',
  env: '环境变量',
  request: '本次覆盖',
}

const toast = useToast()

const settings = ref<AdminModelPriceSyncSettings | null>(null)
const settingsLoading = ref(false)
const settingsError = ref('')
const activeSource = ref('litellm')
const refresh = ref(false)
const fxRateInput = ref('')
const markupInput = ref('')
const preview = ref<AdminModelPriceSyncPreview | null>(null)
const previewLoading = ref(false)
const previewError = ref('')
const selectedModels = ref<string[]>([])
const overrideManual = ref(false)
const itemQuery = ref('')
const itemFilter = ref('all')
const expandedModel = ref('')
const applyResult = ref<AdminModelPriceSyncApplyResult | null>(null)
const applyError = ref('')
const runExpired = ref(false)
const applying = ref(false)
const confirmOpen = ref(false)

let previewSeq = 0
let settingsSeq = 0

const isModelsDev = computed(() => activeSource.value === 'models.dev')
const sourceOptions = computed<SegmentedOption[]>(() => (
  SOURCE_OPTIONS.map(option => ({ ...option, disabled: applying.value }))
))
const previewSource = computed<ModelPriceSyncSource>(() => (
  preview.value?.source === 'models.dev' ? 'models.dev' : 'litellm'
))
const previewItems = computed<AdminModelPriceSyncItem[]>(() => preview.value?.items ?? [])
const previewLockedCount = computed(() => previewItems.value.filter(item => item.manual_locked).length)
const itemByModel = computed(() => new Map(previewItems.value.map(item => [item.model, item])))
const selectedSet = computed(() => new Set(selectedModels.value))
const selectedPreviewItems = computed(() => previewItems.value.filter(item => selectedSet.value.has(item.model)))
const selectedNames = computed(() => selectedPreviewItems.value.map(item => item.model))
const selectedCount = computed(() => selectedNames.value.length)
const selectedLockedCount = computed(() => selectedPreviewItems.value.filter(item => item.manual_locked).length)
const selectedNeedsReviewCount = computed(() => selectedPreviewItems.value.filter(item => needsReview(item)).length)
const currentSourceSetting = computed(() => settings.value?.sources?.[activeSource.value] ?? null)
const unmatchedLocal = computed(() => preview.value?.unmatched_local ?? [])
const shortSha = computed(() => {
  const value = String(preview.value?.source_sha256 || '')
  return value ? value.slice(0, 16) : '—'
})

const parsedFxRate = computed<number | null>(() => {
  const raw = fxRateInput.value.trim()
  if (!raw) return null
  const value = Number(raw)
  return Number.isFinite(value) ? value : null
})

const parsedMarkupBp = computed<number | null>(() => {
  const raw = markupInput.value.trim()
  if (!raw) return null
  const value = Number(raw)
  if (!Number.isFinite(value)) return null
  const bp = Math.round(value * 10000)
  return Number.isFinite(bp) ? bp : null
})

const markupHint = computed(() => {
  const bp = parsedMarkupBp.value
  if (bp === null) return '1 倍 = markup_bp 10000（不加价）'
  return `当前 ×${markupInput.value.trim() || '—'} → markup_bp ${bp}`
})

const paramsError = computed(() => {
  if (isModelsDev.value) return ''
  const fx = parsedFxRate.value
  if (fx === null || fx <= 0 || fx > 100) return '汇率需为大于 0 且不超过 100 的数字（USD→CNY）。'
  const bp = parsedMarkupBp.value
  if (bp === null || bp < 0 || bp > 100000) return '加价倍率需在 0–10 之间（1 倍 = markup_bp 10000）。'
  return ''
})

const previewOutdated = computed(() => Boolean(preview.value) && !previewMatchesInputs())
const applyDisabled = computed(() => (
  !preview.value
  || previewLoading.value
  || applying.value
  || selectedCount.value === 0
  || !previewMatchesInputs()
  || runExpired.value
))

const applyDisabledReason = computed(() => {
  if (applying.value) return '正在写入…'
  if (previewLoading.value) return '正在获取预览…'
  if (!preview.value) return '请先获取预览并勾选模型'
  if (!previewMatchesInputs()) return '预览参数或数据源已变更，请重新获取预览'
  if (runExpired.value) return '预览已过期，请重新获取预览'
  if (selectedCount.value === 0) return '请先勾选要应用的模型'
  return ''
})

const summaryChips = computed<Array<{ label: string; value: number; tone: BadgeTone }>>(() => {
  const summary = (preview.value?.summary ?? {}) as Record<string, unknown>
  const num = (key: string) => Number(summary[key] ?? 0)
  const common = [
    { label: '本地模型', value: num('local_models'), tone: 'muted' as BadgeTone },
    { label: '命中', value: num('matched'), tone: 'success' as BadgeTone },
    { label: '未匹配', value: num('unmatched_local'), tone: 'muted' as BadgeTone },
    { label: '人工锁定', value: num('manual_locked'), tone: 'warning' as BadgeTone },
    { label: '人工冲突', value: num('manual_conflicts'), tone: 'danger' as BadgeTone },
  ]
  if (previewSource.value === 'litellm') {
    return [
      ...common,
      { label: '阶梯', value: num('tiered'), tone: 'warning' as BadgeTone },
      { label: '免费', value: num('free'), tone: 'warning' as BadgeTone },
      { label: '已弃用', value: num('deprecated'), tone: 'danger' as BadgeTone },
    ]
  }
  return [
    ...common,
    { label: '有简介', value: num('with_description'), tone: 'info' as BadgeTone },
    { label: '有上下文', value: num('with_context_length'), tone: 'info' as BadgeTone },
  ]
})

const itemCounts = computed(() => {
  const items = previewItems.value
  return {
    all: items.length,
    available: items.filter(item => !item.manual_locked).length,
    locked: items.filter(item => item.manual_locked).length,
    conflict: items.filter(item => itemConflict(item)).length,
    flagged: items.filter(item => itemHasWarning(item)).length,
  }
})

const filteredItems = computed<AdminModelPriceSyncItem[]>(() => {
  const query = itemQuery.value.trim().toLowerCase()
  const filter = itemFilter.value
  return previewItems.value.filter((item) => {
    if (filter === 'available' && item.manual_locked) return false
    if (filter === 'locked' && !item.manual_locked) return false
    if (filter === 'conflict' && !itemConflict(item)) return false
    if (filter === 'flagged' && !itemHasWarning(item)) return false
    if (!query) return true
    const haystack = [
      item.model,
      item.source_model_id || '',
      item.source_provider || '',
      item.provider || '',
      item.reason || '',
      ...(item.warnings || []),
      item.suggested?.description || '',
      item.current?.description || '',
      ...(item.alternatives || []),
    ].join(' ').toLowerCase()
    return haystack.includes(query)
  })
})

const selectableFiltered = computed(() => (
  filteredItems.value.filter(item => !item.manual_locked || overrideManual.value)
))

const applyResultTone = computed<'success' | 'warning' | 'info'>(() => {
  const result = applyResult.value
  if (!result) return 'info'
  if ((result.failed_count ?? 0) > 0) return 'warning'
  if ((result.applied_count ?? 0) > 0) return 'success'
  return 'info'
})

const confirmMessage = computed(() => {
  const current = preview.value
  if (!current) return ''
  const names = selectedNames.value
  const shown = names.slice(0, 6).join('、')
  const more = names.length > 6 ? ` 等 ${names.length} 项` : ''
  const parts: string[] = []
  parts.push(`将通过「${sourceLabel(current.source)}」写入 ${names.length} 个模型：${shown}${more}。`)
  if (current.source === 'models.dev') {
    parts.push('将写入模型资料（简介 / 上下文 / 类型）；不在建议中的字段不会修改。')
  } else {
    parts.push(`将按预览价写入后台模型价格（汇率 ${current.fx_rate ?? '—'}，加价 ${current.markup_bp ?? '—'} bp = ×${formatMarkupFactor(current.markup_bp)}）。`)
  }
  if (selectedLockedCount.value > 0) {
    parts.push(overrideManual.value
      ? `其中 ${selectedLockedCount.value} 个为人工锁定项，已勾选「覆盖人工价」，将覆盖现有价格 / 资料。`
      : `其中 ${selectedLockedCount.value} 个为人工锁定项（未开启覆盖，后端会跳过）。`)
  }
  if (selectedNeedsReviewCount.value > 0) {
    parts.push(`其中 ${selectedNeedsReviewCount.value} 个带「需核对」标记，请先确认警告。`)
  }
  parts.push('写入成功后，这些模型将标记为人工锁定（manual_locked），之后再次同步需显式覆盖。本版本没有同步历史 / 撤销。')
  parts.push('确认写入？')
  return parts.join(' ')
})

function formatNumberInput(value: unknown): string {
  const number = Number(value)
  return Number.isFinite(number) ? String(number) : ''
}

function formatMarkupFactor(bp: number | null | undefined): string {
  const value = Number(bp)
  if (!Number.isFinite(value)) return '—'
  return (value / 10000).toFixed(4).replace(/0+$/, '').replace(/\.$/, '')
}

function paramSourceLabel(source?: string | null): string {
  if (!source) return '—'
  return PARAM_SOURCE_LABELS[source] || source
}

function sourceLabel(source?: string | null): string {
  if (source === 'models.dev') return 'models.dev 模型介绍'
  if (source === 'litellm') return 'LiteLLM 价格'
  return source || '—'
}

function matchTypeLabel(type?: string | null): string {
  if (type === 'exact') return '精确匹配'
  if (type === 'alias') return '别名匹配'
  if (type === 'normalized') return '规范化匹配'
  return type || '未知匹配'
}

function confidenceLabel(confidence?: string | null): string {
  if (confidence === 'high') return '高置信'
  if (confidence === 'medium') return '中置信'
  if (confidence === 'low') return '低置信'
  return confidence || '—'
}

function confidenceTone(confidence?: string | null): BadgeTone {
  if (confidence === 'high') return 'success'
  if (confidence === 'medium') return 'warning'
  if (confidence === 'low') return 'danger'
  return 'muted'
}

function kindLabel(kind?: string | null): string {
  if (!kind) return '—'
  return KIND_LABELS[kind] || kind
}

function skipReasonLabel(reason?: string | null): string {
  if (!reason) return '未知原因'
  return SKIP_REASON_LABELS[reason] || reason
}

function fieldLabel(field: string): string {
  if (field === 'description') return '简介'
  if (field === 'context_length') return '上下文'
  if (field === 'kind') return '类型'
  return field
}

function itemConflict(item: AdminModelPriceSyncItem): boolean {
  return Boolean(item.manual_price_conflict || item.manual_profile_conflict)
}

function conflictFieldsLabel(item: AdminModelPriceSyncItem): string {
  const fields = item.conflict_fields || []
  if (!fields.length) return ''
  return `：${fields.map(fieldLabel).join('、')}`
}

function itemHasWarning(item: AdminModelPriceSyncItem): boolean {
  const flags = item.flags || {}
  return Boolean(item.warnings?.length || flags.free || flags.tiered || flags.deprecated)
}

function needsReview(item: AdminModelPriceSyncItem): boolean {
  return Boolean(
    item.manual_locked
    || itemConflict(item)
    || itemHasWarning(item)
    || item.match_type !== 'exact'
    || (item.confidence !== undefined && item.confidence !== 'high'),
  )
}

function flagList(item: AdminModelPriceSyncItem): Array<{ label: string; tone: BadgeTone }> {
  const flags = item.flags || {}
  const result: Array<{ label: string; tone: BadgeTone }> = []
  if (flags.free) result.push({ label: '免费 / 促销 $0', tone: 'warning' })
  if (flags.tiered) result.push({ label: '阶梯价', tone: 'warning' })
  if (flags.deprecated) result.push({ label: '已弃用', tone: 'danger' })
  return result
}

function usdBasisLabel(item: AdminModelPriceSyncItem): string {
  const suggested = item.suggested || {}
  if (suggested.usd === undefined || suggested.usd === null) return ''
  const usd = suggested.usd
  if (suggested.usd_basis === 'usd_per_1m_input') return `input $${usd}/1M tokens`
  if (suggested.usd_basis === 'usd_per_image') return `$${usd}/张`
  if (suggested.usd_basis === 'usd_per_second') return `$${usd}/秒`
  if (suggested.usd_basis === 'usd_per_video') return `$${usd}/个视频`
  return `$${usd}`
}

function shortText(value: string | null | undefined, max: number): string {
  const text = String(value || '').trim()
  if (!text) return '—'
  return text.length > max ? `${text.slice(0, max)}…` : text
}

function safeHttpUrl(value?: string | null): string {
  const raw = String(value || '').trim()
  if (!raw) return ''
  try {
    const url = new URL(raw)
    if (url.protocol === 'https:' || url.protocol === 'http:') return url.href
  } catch {
    // Fall through: an invalid URL is rendered as plain text, never as a link.
  }
  return ''
}

function isLocked(item: AdminModelPriceSyncItem): boolean {
  return Boolean(item.manual_locked)
}

function isSelected(model: string): boolean {
  return selectedSet.value.has(model)
}

function toggleSelection(model: string, checked: boolean): void {
  const item = itemByModel.value.get(model)
  if (!item || previewLoading.value || applying.value) return
  if (item.manual_locked && !overrideManual.value) return
  if (checked) {
    if (!selectedModels.value.includes(model)) selectedModels.value = [...selectedModels.value, model]
  } else {
    selectedModels.value = selectedModels.value.filter(name => name !== model)
  }
}

function selectApplicable(): void {
  if (previewLoading.value || applying.value) return
  const additions = selectableFiltered.value.map(item => item.model)
  selectedModels.value = Array.from(new Set([...selectedModels.value, ...additions]))
}

function clearSelection(): void {
  selectedModels.value = []
}

function toggleExpanded(model: string): void {
  expandedModel.value = expandedModel.value === model ? '' : model
}

function previewMatchesInputs(): boolean {
  const current = preview.value
  if (!current) return false
  if (current.source !== activeSource.value) return false
  if (isModelsDev.value) return true
  const fx = parsedFxRate.value
  const bp = parsedMarkupBp.value
  if (fx === null || bp === null) return false
  return Math.abs(Number(current.fx_rate ?? NaN) - fx) < 1e-9 && Number(current.markup_bp) === bp
}

function clearPreviewState(): void {
  previewSeq += 1
  previewLoading.value = false
  preview.value = null
  previewError.value = ''
  selectedModels.value = []
  overrideManual.value = false
  itemQuery.value = ''
  itemFilter.value = 'all'
  expandedModel.value = ''
  applyResult.value = null
  applyError.value = ''
  runExpired.value = false
  confirmOpen.value = false
}

function resetAll(): void {
  settingsSeq += 1
  settingsLoading.value = false
  settings.value = null
  settingsError.value = ''
  activeSource.value = 'litellm'
  refresh.value = false
  fxRateInput.value = ''
  markupInput.value = ''
  applying.value = false
  clearPreviewState()
}

async function loadSettings(): Promise<void> {
  const seq = ++settingsSeq
  settingsLoading.value = true
  settingsError.value = ''
  try {
    const result = await userCenterAdminApi.getModelPriceSyncSettings()
    if (seq !== settingsSeq) return
    settings.value = result
    fxRateInput.value = formatNumberInput(result.fx_rate)
    markupInput.value = formatMarkupFactor(result.markup_bp)
  } catch (err) {
    if (seq !== settingsSeq) return
    settings.value = null
    settingsError.value = errorMessage(err, '读取同步设置失败')
  } finally {
    if (seq === settingsSeq) settingsLoading.value = false
  }
}

async function runPreview(): Promise<void> {
  if (previewLoading.value || applying.value) return
  if (!settings.value) return
  if (paramsError.value) {
    previewError.value = paramsError.value
    return
  }
  const seq = ++previewSeq
  previewLoading.value = true
  previewError.value = ''
  preview.value = null
  selectedModels.value = []
  overrideManual.value = false
  itemQuery.value = ''
  itemFilter.value = 'all'
  expandedModel.value = ''
  applyResult.value = null
  applyError.value = ''
  runExpired.value = false
  confirmOpen.value = false

  const source: ModelPriceSyncSource = isModelsDev.value ? 'models.dev' : 'litellm'
  const payload: AdminModelPriceSyncPreviewPayload = { source, refresh: refresh.value }
  if (source === 'litellm') {
    payload.fx_rate = parsedFxRate.value ?? undefined
    payload.markup_bp = parsedMarkupBp.value ?? undefined
  }

  try {
    const result = await userCenterAdminApi.previewModelPriceSync(payload)
    if (seq !== previewSeq) return
    preview.value = result
  } catch (err) {
    if (seq !== previewSeq) return
    previewError.value = errorMessage(err, `获取${sourceLabel(source)}预览失败`)
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

function isRunExpiredMessage(message: string): boolean {
  return /过期|预览不存在|重新\s*preview/i.test(message)
}

function askApply(): void {
  if (applyDisabled.value) return
  confirmOpen.value = true
}

function onConfirmApply(): void {
  confirmOpen.value = false
  void applySelected()
}

async function refreshPreviewAfterApply(current: AdminModelPriceSyncPreview): Promise<void> {
  const seq = ++previewSeq
  previewLoading.value = true
  previewError.value = ''
  try {
    const source: ModelPriceSyncSource = current.source === 'models.dev' ? 'models.dev' : 'litellm'
    const payload: AdminModelPriceSyncPreviewPayload = { source, refresh: false }
    if (source === 'litellm') {
      payload.fx_rate = current.fx_rate ?? parsedFxRate.value ?? undefined
      payload.markup_bp = current.markup_bp ?? parsedMarkupBp.value ?? undefined
    }
    const result = await userCenterAdminApi.previewModelPriceSync(payload)
    if (seq !== previewSeq) return
    preview.value = result
  } catch (err) {
    if (seq !== previewSeq) return
    preview.value = null
    previewError.value = `应用已完成，但刷新预览失败：${errorMessage(err, '请重新获取预览')}`
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

async function applySelected(): Promise<void> {
  if (applying.value) return
  const current = preview.value
  if (!current || selectedNames.value.length === 0 || !previewMatchesInputs() || runExpired.value) return
  const names = [...selectedNames.value]
  const override = overrideManual.value && selectedLockedCount.value > 0

  applying.value = true
  applyError.value = ''
  try {
    const result = await userCenterAdminApi.applyModelPriceSync({
      run_id: current.run_id,
      models: names,
      confirm: true,
      override_manual: override,
    })
    applyResult.value = result
    toast.success(result.message || `已应用 ${result.applied_count ?? 0} 项`)
    emit('applied', result)
    selectedModels.value = []
    overrideManual.value = false
    applying.value = false
    await refreshPreviewAfterApply(current)
  } catch (err) {
    const message = errorMessage(err, '应用同步结果失败')
    applyError.value = message
    runExpired.value = isRunExpiredMessage(message)
    toast.error(message)
  } finally {
    applying.value = false
  }
}

function requestClose(): void {
  if (applying.value) return
  confirmOpen.value = false
  emit('close')
}

watch(overrideManual, (enabled) => {
  if (enabled) return
  selectedModels.value = selectedModels.value.filter(name => !itemByModel.value.get(name)?.manual_locked)
})

watch(activeSource, () => {
  if (applying.value) return
  clearPreviewState()
})

watch(() => props.open, (isOpen) => {
  if (isOpen) {
    resetAll()
    void loadSettings()
  } else {
    settingsSeq += 1
    previewSeq += 1
    previewLoading.value = false
    settingsLoading.value = false
    confirmOpen.value = false
    applying.value = false
  }
}, { immediate: true })

onBeforeUnmount(() => {
  settingsSeq += 1
  previewSeq += 1
})
</script>
