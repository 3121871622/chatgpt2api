<template>
  <div
    ref="accountPageRootRef"
    class="accounts-page relative"
    :class="{ 'lg:flex lg:min-h-0 lg:flex-1 lg:flex-col': isWorkspaceLayout }"
  >
    <PagePanel
      class="accounts-panel flex flex-col gap-5"
      :class="{ 'min-h-0 flex-1': isWorkspaceLayout }"
    >
      <AccountCredentialSummaryCards
        :summary="summary"
        :loading="summaryLoading"
        :error="summaryError"
        :active-key="summaryActiveFilter"
        @select="applySummaryCardFilter"
        @retry="loadSummary"
      />

      <div class="accounts-toolbar">
        <div class="accounts-toolbar-row accounts-toolbar-row-main">
          <FilterToolbar class="accounts-toolbar-filters" :bordered="false">
            <Input
              :model-value="keyword"
              type="text"
              placeholder="搜索账号 ID / 邮箱 / 用户 ID / 套餐 / 来源"
              block
              root-class="min-w-[14rem] flex-1 md:max-w-sm"
              @update:model-value="keyword = $event"
            />
            <span
              class="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap text-xs text-muted-foreground"
              title="关键词同时匹配 Access Token 内容；Token 较长，开启后搜索会变慢"
            >
              <Checkbox
                :model-value="searchToken"
                @update:model-value="searchToken = Boolean($event)"
              >
                包含 Token
              </Checkbox>
            </span>
            <GroupedSelectMenu
              v-model="statusFilter"
              :options="statusFilterOptions"
              placeholder="状态筛选"
              selected-indicator="none"
              aria-label="账号状态筛选"
            />
            <GroupedSelectMenu
              v-model="groupFilter"
              :options="groupFilterOptions"
              placeholder="账号组"
              selected-indicator="none"
              aria-label="账号组筛选"
            />
            <GroupedSelectMenu
              v-model="credentialFilter"
              :options="credentialFilterOptions"
              placeholder="凭据筛选"
              selected-indicator="none"
              aria-label="账号凭据筛选"
            />
            <GroupedSelectMenu
              v-model="sortFilter"
              :options="sortFilterOptions"
              placeholder="排序方式"
              selected-indicator="none"
              aria-label="账号排序方式"
            />
          </FilterToolbar>

          <div class="accounts-toolbar-view">
            <Checkbox
              v-if="viewMode === 'cards'"
              :model-value="allVisibleSelected"
              :indeterminate="someVisibleSelected"
              @update:model-value="toggleSelectAllVisible"
            >
              全选本页
            </Checkbox>
            <ViewModeSwitch
              :model-value="viewMode"
              list-label="列表视图"
              cards-label="卡片视图"
              @update:model-value="setViewMode"
            />
          </div>
        </div>

        <div class="accounts-toolbar-row accounts-toolbar-row-actions">
          <div class="accounts-toolbar-action-cluster">
            <FilterToolbar class="accounts-toolbar-group accounts-toolbar-group-ops" :bordered="false" gap="tight">
              <Button
                size="sm"
                variant="outline"
                :root-class="accountToolbarButtonClass"
                :disabled="accountGroupsLoading"
                @click="openAccountGroupsModal"
              >
                账号组管理
              </Button>
              <FloatingActionMenu
                label="导入 / 添加"
                :items="accountEntryItems"
                :disabled="importBusy || batchBusy || accountOperationBusy"
                align="left"
                :trigger-class="accountToolbarMenuClass"
                @select="handleAccountEntryAction"
              />
              <FloatingActionMenu
                :label="exportBusy ? '正在准备导出…' : '导出'"
                :items="exportMenuItems"
                :disabled="exportBusy"
                align="left"
                :trigger-class="accountToolbarMenuClass"
                @select="handleExportAction"
              />
              <FloatingActionMenu
                :label="batchMenuLabel"
                :items="batchMenuItems"
                :disabled="batchBusy || accountOperationBusy || accountAllTotal === 0"
                align="left"
                :trigger-class="accountToolbarMenuClass"
                @select="handleBatchAction"
              />
              <span
                v-if="exportStatusText"
                class="inline-flex shrink-0 items-center gap-1.5 text-xs text-muted-foreground"
                role="status"
              >
                <Icon icon="lucide:loader-circle" class="h-3.5 w-3.5 animate-spin" />
                {{ exportStatusText }}
              </span>
            </FilterToolbar>
          </div>

          <FilterToolbar class="accounts-toolbar-group accounts-toolbar-group-refresh" :bordered="false" gap="tight">
            <Button
              size="sm"
              variant="outline"
              :root-class="accountToolbarSecondaryClass"
              :disabled="loading"
              @click="loadData()"
            >
              刷新列表
            </Button>
          </FilterToolbar>
        </div>
      </div>

      <div
        v-if="loadError || accountGroupsError || restoredOperationNotice"
        class="accounts-observability space-y-2"
      >
        <div v-if="loadError" class="accounts-error-bar" role="alert">
          <div class="flex min-w-0 items-start gap-2">
            <Icon icon="lucide:triangle-alert" class="mt-0.5 h-4 w-4 shrink-0" />
            <div class="min-w-0">
              <p class="text-sm font-medium">账号列表加载失败</p>
              <p class="mt-0.5 break-words text-xs leading-5">{{ loadError }}</p>
            </div>
          </div>
          <div class="flex shrink-0 flex-wrap items-center gap-2">
            <span
              v-if="!loading && visibleAccounts.length > 0"
              class="text-[11px] opacity-80"
            >
              当前保留上次成功加载的 {{ visibleAccounts.length }} 个账号
            </span>
            <Button size="xs" variant="outline" :disabled="loading" @click="retryLoad">
              {{ loading ? '重试中…' : '重试' }}
            </Button>
          </div>
        </div>

        <div v-if="accountGroupsError" class="accounts-warning-bar" role="status">
          <span class="inline-flex min-w-0 items-start gap-2">
            <Icon icon="lucide:triangle-alert" class="mt-0.5 h-4 w-4 shrink-0" />
            <span class="min-w-0 break-words">
              账号组加载失败（筛选与绑定分组可能不完整）：{{ accountGroupsError }}
            </span>
          </span>
          <Button
            size="xs"
            variant="outline"
            :disabled="accountGroupsLoading"
            @click="loadAccountGroups()"
          >
            {{ accountGroupsLoading ? '重试中…' : '重试加载账号组' }}
          </Button>
        </div>

        <div v-if="restoredOperationNotice" class="accounts-resume-bar" role="status">
          <span class="inline-flex min-w-0 flex-wrap items-center gap-2">
            <Icon icon="lucide:loader-circle" class="h-4 w-4 shrink-0 animate-spin" />
            <span class="font-medium">{{ restoredOperationNotice }}</span>
            <span class="min-w-0 break-words">{{ refreshProgressTitle }}</span>
            <span v-if="refreshProgress" class="tabular-nums opacity-80">
              {{ refreshProgress.processed || 0 }} / {{ refreshProgress.total || 0 }}
            </span>
          </span>
          <Button size="xs" variant="outline" @click="openRefreshProgress">
            查看进度
          </Button>
        </div>
      </div>

      <AccountSelectionBar
        :selected-count="selectedCount"
        :matching-total="accountListTotal"
        :all-total="accountAllTotal"
        :scoped-selection-active="scopedSelectionActive"
        :selection-scope-mode="selectionScopeMode"
        :all-matching-selected="allMatchingSelected"
        :filter-summary="activeFilterSummary"
        :batch-menu-items="batchMenuItems"
        :disabled="batchBusy || accountOperationBusy"
        @clear="clearSelection"
        @select-matching="selectAllMatching"
        @batch-action="handleBatchAction"
      />

      <div
        class="accounts-results relative"
        :class="[
          isWorkspaceLayout ? 'flex min-h-0 flex-1 flex-col' : '',
          { 'accounts-results--busy': loading && visibleAccounts.length > 0 },
        ]"
      >
        <div
          v-if="loading && visibleAccounts.length > 0"
          class="accounts-results-busy"
          role="status"
          aria-live="polite"
        >
          <Icon icon="lucide:loader-circle" class="h-4 w-4 shrink-0 animate-spin" />
          <span>正在更新账号列表…</span>
          <span v-if="appliedKeyword || statusFilter !== 'all' || groupFilter !== 'all' || credentialFilter !== 'all' || searchToken" class="opacity-75">
            已应用当前筛选条件
          </span>
        </div>

        <PageLoadingState
          v-if="viewMode === 'cards' && loading && visibleAccounts.length === 0"
          title="正在加载账号"
          description="读取账号列表、分组和分页状态。"
        />

        <TableShell
          v-else-if="viewMode === 'list'"
          :scroll-mode="isWorkspaceLayout ? 'contained' : 'page'"
          sticky-header
          unframed
          :loading="loading && visibleAccounts.length === 0"
          loading-title="正在加载账号"
          loading-description="读取账号列表、分组和分页状态。"
          :show-empty="!loading && visibleAccounts.length === 0"
          :empty-colspan="10"
          :scroll-class="isWorkspaceLayout ? 'max-h-[min(36rem,60dvh)] lg:max-h-none' : ''"
          table-class="min-w-[760px] w-full lg:min-w-[980px]"
          head-class="tracking-[0.16em]"
        >
          <template #head>
            <tr>
                <th class="w-12 py-2.5 pr-4">
                  <Checkbox
                    :model-value="allVisibleSelected"
                    :indeterminate="someVisibleSelected"
                    @update:model-value="toggleSelectAllVisible"
                  >
                    <span class="sr-only">全选当前页账号</span>
                  </Checkbox>
                </th>
                <th class="py-2.5 pr-5">AT / RT</th>
                <th class="py-2.5 pr-5">来源 / 套餐</th>
                <th class="py-2.5 pr-5">状态</th>
                <th class="py-2.5 pr-5">账户信息</th>
                <th class="hidden py-2.5 pr-5 md:table-cell">创建时间</th>
                <th class="hidden py-2.5 pr-5 md:table-cell">图片额度</th>
                <th class="hidden py-2.5 pr-5 md:table-cell">恢复时间</th>
                <th class="hidden py-2.5 pr-5 md:table-cell">成功 / 失败</th>
                <th class="py-2.5 pr-3 text-right">操作</th>
            </tr>
          </template>
          <template #empty>
            <EmptyState
              v-if="loadError"
              plain
              tone="error"
              title="账号列表加载失败"
              :description="loadError"
            >
              <template #actions>
                <Button size="sm" variant="outline" :disabled="loading" @click="retryLoad">
                  重试加载账号
                </Button>
              </template>
            </EmptyState>
            <EmptyState
              v-else
              plain
              :title="hasActiveFilters ? '没有符合条件的账号' : '暂无账号数据'"
              :description="hasActiveFilters
                ? '当前筛选条件下没有匹配账号，可调整或清空筛选后再试。'
                : '可以先用 OAuth 登录已有账号，也可以导入 Access Token、Session JSON 或账号 JSON 文件。'"
            />
          </template>
          <tr
            v-if="topSpacerHeight > 0"
            aria-hidden="true"
            :style="{ height: `${topSpacerHeight}px` }"
          >
            <td :colspan="10"></td>
          </tr>
          <AccountTableRow
                v-for="entry in visibleAccountRows"
                :key="entry.item.id"
                :item="entry.item"
                :selection="selection"
                :syncing="syncingAccountIds.has(entry.item.id)"
                :refreshing-access-token="refreshingAccessTokenAccountIds.has(entry.item.id)"
                :busy="batchBusy || accountOperationBusy"
                :status-detail-card-class="accountStatusDetailCardClass"
                :status-detail="accountStatusDetailText(entry.item)"
                @toggle-select="toggleSelect"
                @copy-credential="copyAccountCredential"
                @edit="openEditModal"
                @test="openAccountTest"
                @toggle-enabled="toggleEnabled"
                @sync-account="syncAccount"
                @refresh-access-token="refreshAccessToken"
                @remove="removeAccount"
              />
          <tr
            v-if="bottomSpacerHeight > 0"
            aria-hidden="true"
            :style="{ height: `${bottomSpacerHeight}px` }"
          >
            <td :colspan="10"></td>
          </tr>
        </TableShell>

        <div
          v-else
          class="accounts-card-results scrollbar-slim grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3"
          :class="isWorkspaceLayout ? 'accounts-card-results--contained min-h-0 flex-1 overflow-y-auto' : ''"
        >
          <div v-if="!loading && visibleAccounts.length === 0" class="col-span-full">
            <EmptyState
              v-if="loadError"
              plain
              tone="error"
              title="账号列表加载失败"
              :description="loadError"
            >
              <template #actions>
                <Button size="sm" variant="outline" :disabled="loading" @click="retryLoad">
                  重试加载账号
                </Button>
              </template>
            </EmptyState>
            <EmptyState
              v-else
              plain
              :title="hasActiveFilters ? '没有符合条件的账号' : '暂无账号数据'"
              :description="hasActiveFilters
                ? '当前筛选条件下没有匹配账号，可调整或清空筛选后再试。'
                : '可以先用 OAuth 登录已有账号，也可以导入 Access Token、Session JSON 或账号 JSON 文件。'"
            />
          </div>

          <AccountGridCard
            v-for="item in visibleAccounts"
            :key="`${item.id}-card`"
            :item="item"
            :selection="selection"
            :syncing="syncingAccountIds.has(item.id)"
            :refreshing-access-token="refreshingAccessTokenAccountIds.has(item.id)"
            :busy="batchBusy || accountOperationBusy"
            :status-detail-card-class="accountStatusDetailCardClass"
            :status-detail="accountStatusDetailText(item)"
            @toggle-select="toggleSelect"
            @copy-credential="copyAccountCredential"
            @edit="openEditModal"
            @test="openAccountTest"
            @toggle-enabled="toggleEnabled"
            @sync-account="syncAccount"
            @refresh-access-token="refreshAccessToken"
            @remove="removeAccount"
          />
        </div>
      </div>

      <ListPagination
        v-model:page="currentPage"
        v-model:page-size="pageSize"
        v-model:layout-mode="listLayoutMode"
        :total-count="accountListTotal"
        :page-size-options="pageSizeOptions"
        unit="个账号"
        :disabled="loading"
        show-edge-buttons
        show-page-jump
      >
        <template #summary="{ visibleCount, totalCount, unit }">
          <span class="inline-flex flex-wrap items-center gap-2">
            <span>当前展示 {{ visibleCount }} / {{ totalCount }} {{ unit }}</span>
            <span class="inline-flex items-center gap-1 text-xs text-muted-foreground">
              <span>自定义</span>
              <input
                class="accounts-page-size-input h-7 w-20 rounded-md border border-border bg-background px-2 text-xs text-foreground"
                type="number"
                inputmode="numeric"
                min="1"
                :max="pageSizeMax"
                :value="pageSize"
                aria-label="自定义每页账号数量"
                @change="setCustomPageSize(($event.target as HTMLInputElement).value)"
              />
              <span>条/页</span>
            </span>
          </span>
        </template>
      </ListPagination>
    </PagePanel>

    <AccountTestModal
      v-if="showAccountTestModal"
      :open="showAccountTestModal"
      :account="accountTestAccount"
      :mode="accountTestMode"
      :model="accountTestModel"
      :prompt="accountTestPrompt"
      :model-options="accountTestModelOptions"
      :model-catalog-loading="accountTestModelCatalogLoading"
      :running="accountTestRunning"
      :result="accountTestResult"
      @close="closeAccountTest"
      @run="runAccountTest"
      @update:mode="setAccountTestMode"
      @update:model="accountTestModel = $event"
      @update:prompt="accountTestPrompt = $event"
    />

    <ModalShell
      :open="showModal"
      :aria-label="editingId ? '编辑账号' : '添加账号'"
      :z-index="120"
    >
            <ModalHeader
              :title="editingId ? '编辑账号' : '添加账号'"
              :bordered="false"
              :close-disabled="saving"
              compact
              @close="closeModal"
        />

            <ModalBody density="compact" class="space-y-3">
                <FormSection v-if="editingId" title="账号身份" surface="plain">
                  <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    <label class="text-xs">
                      <span class="ui-field-label">邮箱</span>
                      <Input :model-value="form.email || '未获取'" disabled block />
                    </label>
                    <label class="text-xs">
                      <span class="ui-field-label">管理 ID</span>
                      <Input :model-value="form.id" disabled block root-class="font-mono" />
                    </label>
                  </div>
                </FormSection>

                <FormSection title="账号凭据" surface="plain">
                  <div class="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                  <label class="block text-xs">
                    <span class="ui-field-label">AT{{ editingId ? '' : '（必填）' }}</span>
                    <textarea
                      v-model.trim="form.access_token"
                      rows="3"
                      class="ui-textarea-sm font-mono"
                      :placeholder="editingId ? '留空表示不修改' : '粘贴完整 access token'"
                      autocomplete="off"
                      spellcheck="false"
                    ></textarea>
                  </label>
                  <label class="block text-xs">
                    <span class="ui-field-label">RT（可选）</span>
                    <textarea
                      v-model.trim="form.refresh_token"
                      rows="3"
                      class="ui-textarea-sm font-mono"
                      :placeholder="editingId ? '留空表示不修改' : '粘贴 refresh token'"
                      autocomplete="off"
                      spellcheck="false"
                    ></textarea>
                  </label>
                  </div>
                </FormSection>

                <FormSection title="账号设置" surface="plain">
                  <div class="grid grid-cols-1 gap-2 md:grid-cols-2">
                    <label class="text-xs">
                      <span class="ui-field-label">套餐</span>
                      <Input
                        :model-value="form.type"
                        block
                        placeholder="留空表示未知（Free / Plus / Pro）"
                        @update:model-value="form.type = $event.trim()"
                      />
                    </label>
                    <div class="text-xs">
                      <span class="ui-field-label">来源</span>
                      <GroupedSelectMenu
                        v-model="form.source_type"
                        :options="accountSourceOptions"
                        placeholder="来源"
                        selected-indicator="none"
                        aria-label="账号来源"
                        block
                      />
                    </div>
                    <label class="text-xs">
                      <span class="ui-field-label">图片额度</span>
                      <Input
                        :model-value="form.quota"
                        type="number"
                        block
                        placeholder="留空表示未知"
                        @update:model-value="form.quota = $event.trim()"
                      />
                    </label>
                    <label class="text-xs">
                      <span class="ui-field-label">账号组</span>
                      <GroupedSelectMenu
                        v-model="form.group_id"
                        :options="accountGroupOptions"
                        :disabled="accountGroupsLoading"
                        aria-label="账号组"
                        selected-indicator="none"
                        block
                      />
                    </label>
                    <div class="space-y-2 text-xs md:col-span-2">
                      <div class="grid grid-cols-1 gap-2 md:grid-cols-[11rem_minmax(0,1fr)]">
                        <label>
                          <span class="ui-field-label">代理模式</span>
                          <GroupedSelectMenu
                            :model-value="proxyMode"
                            :options="accountProxyModeOptions"
                            aria-label="代理模式"
                            selected-indicator="none"
                            block
                            @update:model-value="setProxyMode"
                          />
                        </label>

                        <label v-if="proxyMode === 'group'">
                          <span class="ui-field-label">代理组（多节点）</span>
                          <GroupedSelectMenu
                            :model-value="selectedProxyGroupId"
                            :options="proxyGroupOptions"
                            :disabled="accountGroupsLoading"
                            aria-label="代理组"
                            selected-indicator="none"
                            block
                            @update:model-value="selectProxyGroup"
                          />
                        </label>

                        <label v-else-if="proxyMode === 'custom'">
                          <span class="ui-field-label">自定义代理</span>
                          <Input
                            :model-value="customProxyInput"
                            block
                            root-class="font-mono"
                            placeholder="http://127.0.0.1:7890"
                            @update:model-value="setCustomProxyInput"
                          />
                        </label>

                        <SurfaceBox v-else tone="muted" dashed density="compact" class="flex min-h-[3.25rem] items-center">
                          {{ proxyMode === 'direct' ? '该账号强制直连，不读取账号组或默认出口。' : '该账号不单独指定代理，会按账号组代理、默认出口顺序回退。' }}
                        </SurfaceBox>
                      </div>

                      <SurfaceBox tone="muted" density="compact" class="flex flex-wrap items-center justify-between gap-2">
                        <div class="min-w-0">
                          <span class="ui-field-label">当前代理</span>
                          <p class="mt-1 max-w-full truncate text-xs text-foreground" :title="accountProxyPreview">{{ accountProxyPreview }}</p>
                        </div>
                        <div class="flex flex-wrap items-center gap-2">
                          <Button
                            v-if="proxyMode === 'group'"
                            size="xs"
                            variant="outline"
                            root-class="min-w-24 justify-center"
                            :disabled="accountGroupsLoading"
                            @click="loadAccountGroups()"
                          >
                            {{ accountGroupsLoading ? '刷新中...' : '刷新代理组' }}
                          </Button>
                          <Button
                            v-if="proxyMode !== 'direct'"
                            size="xs"
                            variant="outline"
                            root-class="min-w-24 justify-center"
                            :disabled="proxyTesting || accountGroupsLoading"
                            @click="testAccountProxy"
                          >
                            {{ proxyTesting ? '测试中...' : '测试当前代理' }}
                          </Button>
                          <span v-else class="text-[11px] text-muted-foreground">直连模式无需测试出口</span>
                        </div>
                      </SurfaceBox>
                    </div>
                  </div>
                </FormSection>
            </ModalBody>

            <ModalFooter :bordered="false">
              <Button size="xs" variant="primary" root-class="min-w-14 justify-center" :disabled="saving" @click="saveAccount">
                {{ saving ? '保存中...' : '保存' }}
              </Button>
            </ModalFooter>
    </ModalShell>

    <ModalShell
      :open="showAccountGroupsModal"
      aria-label="账号组管理"
      :z-index="130"
    >
            <ModalHeader
              title="账号组管理"
              subtitle="先创建账号组，再在账号列表勾选账号批量绑定。"
              :close-disabled="accountGroupSaving"
              compact
              @close="closeAccountGroupsModal"
            />

            <div class="grid grid-cols-1 gap-0 md:grid-cols-[18rem_1fr]">
              <div class="border-b border-border bg-muted/20 p-4 md:border-b-0 md:border-r">
                <div class="space-y-3">
                  <p class="text-sm font-medium text-foreground">
                    {{ editingAccountGroupId ? '编辑账号组' : '新建账号组' }}
                  </p>

                  <label class="block text-xs">
                    <span class="ui-field-label">账号组名称</span>
                    <Input
                      :model-value="accountGroupForm.name"
                      block
                      placeholder="高额度账号 / Codex / 手动 Token"
                      @update:model-value="accountGroupForm.name = $event.trim()"
                    />
                  </label>

                  <div class="space-y-2 text-xs">
                    <label class="block">
                      <span class="ui-field-label">默认出口</span>
                      <GroupedSelectMenu
                        :model-value="accountGroupProxyMode"
                        :options="accountProxyModeOptions"
                        aria-label="账号组默认代理模式"
                        selected-indicator="none"
                        block
                        @update:model-value="setAccountGroupProxyMode"
                      />
                    </label>

                    <label v-if="accountGroupProxyMode === 'group'" class="block">
                      <span class="ui-field-label">代理组（多节点）</span>
                      <GroupedSelectMenu
                        :model-value="selectedAccountGroupProxyGroupId"
                        :options="accountGroupProxyOptions"
                        :disabled="accountGroupsLoading"
                        aria-label="账号组默认代理组"
                        selected-indicator="none"
                        block
                        @update:model-value="selectAccountGroupProxyGroup"
                      />
                    </label>

                    <label v-else-if="accountGroupProxyMode === 'custom'" class="block">
                      <span class="ui-field-label">自定义代理</span>
                      <Input
                        :model-value="accountGroupCustomProxyInput"
                        block
                        root-class="font-mono"
                        placeholder="http://127.0.0.1:7890"
                        @update:model-value="setAccountGroupCustomProxyInput"
                      />
                    </label>

                    <SurfaceBox v-else tone="muted" dashed density="compact" class="min-h-[2.75rem]">
                      {{ accountGroupProxyMode === 'direct' ? '该账号组强制直连，组内账号不会回退默认出口。' : '账号组不单独指定代理，组内账号会继续回退默认出口。' }}
                    </SurfaceBox>

                    <SurfaceBox tone="muted" density="compact">
                      <span class="ui-field-label">当前代理</span>
                      <p class="mt-1 truncate text-xs text-foreground" :title="accountGroupProxyPreview">{{ accountGroupProxyPreview }}</p>
                    </SurfaceBox>
                  </div>

                  <SurfaceBox tag="label" density="compact" class="flex items-center gap-2">
                    <Checkbox
                      :model-value="accountGroupForm.enabled"
                      @update:model-value="accountGroupForm.enabled = Boolean($event)"
                    />
                    启用账号组
                  </SurfaceBox>

                  <label class="block text-xs">
                    <span class="ui-field-label">备注</span>
                    <textarea
                      v-model.trim="accountGroupForm.notes"
                      rows="3"
                      class="ui-textarea-sm"
                      placeholder="例如：高额度账号默认走香港代理池"
                    ></textarea>
                  </label>

                  <Button size="sm" variant="primary" root-class="w-full justify-center" :disabled="accountGroupSaving" @click="saveAccountGroup">
                    {{ accountGroupSaving ? '保存中...' : editingAccountGroupId ? '保存账号组' : '创建账号组' }}
                  </Button>
                </div>
              </div>

              <div class="max-h-[32rem] overflow-y-auto p-4">
                <StateBlock v-if="accountGroupRows.length === 0" dashed>
                  还没有账号组。先在左侧创建，比如高额度账号、Codex、手动 Token。
                </StateBlock>

                <div v-else class="space-y-2">
                  <InfoCard
                    v-for="group in accountGroupRows"
                    :key="group.id"
                    tag="article"
                    density="compact"
                  >
                    <div class="flex flex-wrap items-start justify-between gap-3">
                      <div class="min-w-0">
                        <div class="flex flex-wrap items-center gap-2">
                          <p class="font-medium text-foreground">{{ group.name }}</p>
                          <StateBadge :tone="group.enabled ? 'success' : 'muted'" size="xs">
                            {{ group.enabled ? '启用' : '停用' }}
                          </StateBadge>
                        </div>
                        <p class="mt-1 text-xs text-muted-foreground">
                          {{ group.account_count }} 个账号 · 默认出口：{{ group.proxy_label }}
                        </p>
                        <p v-if="group.notes" class="mt-1 line-clamp-2 text-xs text-muted-foreground">{{ group.notes }}</p>
                      </div>

                      <div class="flex shrink-0 items-center gap-2">
                        <Button size="xs" variant="outline" :disabled="accountGroupSaving" @click="editAccountGroup(group.raw)">
                          编辑
                        </Button>
                        <Button size="xs" variant="outline" root-class="text-rose-600" :disabled="accountGroupSaving" @click="deleteAccountGroup(group.raw)">
                          删除
                        </Button>
                      </div>
                    </div>
                  </InfoCard>
                </div>
              </div>
            </div>
    </ModalShell>

    <ModalShell
      :open="showImportModal"
      aria-label="导入账号"
      :z-index="120"
    >
            <ModalHeader title="导入账号" :close-disabled="importModalBusy" compact @close="closeImportModal" />

            <div class="grid grid-cols-1 gap-0 md:grid-cols-[15rem_1fr]">
              <div class="flex flex-col border-b border-border bg-muted/20 p-3 md:border-b-0 md:border-r">
                <div class="space-y-1">
                  <button
                    v-for="option in importModeOptions"
                    :key="option.value"
                    type="button"
                    class="min-h-10 w-full rounded-full px-4 py-2 text-left text-sm transition-colors"
                    :class="importMode === option.value ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-card hover:text-foreground'"
                    :disabled="importModalBusy"
                    @click="setImportMode(option.value)"
                  >
                    {{ option.label }}
                  </button>
                </div>
                <AccountImportTargetGroupField
                  v-model="importTargetGroupValue"
                  class="mt-3 border-t border-border pt-3"
                  :groups="accountGroups"
                  :loading="accountGroupsLoading"
                  :disabled="importModalBusy"
                />
              </div>

              <div class="min-h-[clamp(26rem,55vh,42rem)] p-4">
                <div v-if="importMode === 'oauth_login'" class="space-y-3">
                  <ImportModePanel
                    title="OAuth 登录已有账号"
                    description="用浏览器登录 ChatGPT，回填 callback URL 后保存 RT，用于 AT 临期自动续期。"
                  />
                  <div class="grid grid-cols-1 gap-3">
                    <label class="block text-xs">
                      <span class="ui-field-label">账号邮箱（可选）</span>
                      <Input
                        :model-value="oauthEmailHint"
                        type="email"
                        block
                        placeholder="name@example.com"
                        :disabled="importBusy"
                        @update:model-value="oauthEmailHint = $event.trim()"
                      />
                    </label>

                    <div class="flex flex-wrap gap-2">
                      <Button size="xs" variant="primary" :disabled="importBusy" @click="startOAuthLogin">
                        {{ oauthAuthorizeUrl ? '重新生成授权链接' : '生成并打开授权页面' }}
                      </Button>
                      <Button v-if="oauthAuthorizeUrl" size="xs" variant="outline" :disabled="importBusy" @click="openOAuthAuthorizeUrl">
                        打开授权页面
                      </Button>
                      <Button v-if="oauthAuthorizeUrl" size="xs" variant="outline" :disabled="importBusy" @click="copyOAuthAuthorizeUrl">
                        复制授权链接
                      </Button>
                    </div>

                    <SurfaceBox v-if="oauthAuthorizeUrl" tone="muted" density="compact" wrap>
                      授权链接已生成。登录完成后，把浏览器最终跳转到的 callback URL 粘贴到下方。
                      <span v-if="oauthRedirectUriPrefix">目标地址：{{ oauthRedirectUriPrefix }}</span>
                    </SurfaceBox>

                    <label class="block text-xs">
                      <span class="ui-field-label">Callback URL / Code</span>
                      <textarea
                        v-model.trim="oauthCallbackText"
                        rows="5"
                        class="ui-textarea-sm font-mono"
                        placeholder="粘贴完整 callback URL，或只粘贴 code"
                        :disabled="importBusy || !oauthSessionId"
                      ></textarea>
                    </label>

                    <div class="flex justify-end">
                      <Button
                        size="xs"
                        variant="primary"
                        :disabled="importBusy || !oauthSessionId || !oauthCallbackText.trim()"
                        @click="finishOAuthLogin"
                      >
                        {{ importBusy ? '导入中...' : '完成导入' }}
                      </Button>
                    </div>
                  </div>
                </div>

                <div v-else-if="importMode === 'access_token'" class="space-y-3">
                  <ImportModePanel
                    title="导入 Access Token"
                    description="支持直接粘贴，一行一个；也支持从 TXT 文件读取，一行一个。"
                  />
                  <textarea
                    v-model.trim="manualTokenText"
                    rows="10"
                    class="ui-textarea-sm font-mono"
                    placeholder="一行一个 access token"
                  ></textarea>
                  <div class="flex flex-wrap justify-end gap-2">
                    <Button size="xs" variant="outline" :disabled="importBusy" @click="openManualTokenFile">
                      读取 TXT 文件
                    </Button>
                    <Button size="xs" variant="primary" :disabled="importBusy || !manualTokenText.trim()" @click="importManualTokenText">
                      {{ importBusy ? '导入中...' : '开始导入' }}
                    </Button>
                  </div>
                </div>

                <div v-else-if="importMode === 'session_json'" class="space-y-3">
                  <ImportModePanel title="导入 Session JSON">
                    <template #description>
                      <p class="mt-1 text-xs leading-6 text-muted-foreground">
                        打开
                        <a
                          href="https://chatgpt.com/api/auth/session"
                          target="_blank"
                          rel="noopener noreferrer"
                          class="font-medium text-primary underline decoration-primary/35 underline-offset-2 hover:decoration-primary"
                        >https://chatgpt.com/api/auth/session</a>，复制完整 JSON，系统会保留其中的 AT、RT 和 ID Token；该接口通常不包含长期 RT。
                      </p>
                    </template>
                  </ImportModePanel>
                  <textarea v-model.trim="sessionJsonText" rows="12" class="ui-textarea-sm font-mono" placeholder="粘贴完整 session JSON"></textarea>
                  <div class="flex justify-end">
                    <Button size="xs" variant="primary" :disabled="importBusy || !sessionJsonText.trim()" @click="importSessionJson">
                      {{ importBusy ? '导入中...' : '开始导入' }}
                    </Button>
                  </div>
                </div>

                <div v-else-if="importMode === 'backup_json'" class="space-y-3">
                  <ImportModePanel
                    title="导入完整备份文件"
                    description="读取本系统导出的完整账号 JSON，直接恢复已保存的凭据和账号配置，不请求远程接口验证。"
                  />
                  <StateBlock dashed compact>
                    <Button size="sm" variant="outline" :disabled="importBusy" @click="openAccountFileDialog">
                      选择备份 JSON 文件
                    </Button>
                  </StateBlock>
                </div>

                <div v-else-if="importMode === 'cpa_json' || importMode === 'sub2api_json'" class="space-y-3">
                  <ImportModePanel
                    :title="importMode === 'sub2api_json' ? '导入 Sub2API JSON 文件' : '导入 CPA JSON 文件'"
                    :description="importMode === 'sub2api_json'
                      ? '读取 Sub2API 导出的 JSON 文件，提取账号凭据并同步账号信息与额度。'
                      : '从一个或多个 CPA JSON 文件提取账号凭据，并请求远程接口验证、同步账号信息与额度。'"
                  />
                  <StateBlock dashed compact>
                    <Button size="sm" variant="outline" :disabled="importBusy" @click="openAccountFileDialog">
                      选择 {{ importMode === 'sub2api_json' ? 'Sub2API' : 'CPA' }} JSON 文件
                    </Button>
                  </StateBlock>
                </div>

                <div v-else-if="importMode === 'remote_cpa'" class="space-y-3">
                  <RemoteAccountImportPanel
                    mode="cpa"
                    external-tracking
                    :target-group-id="resolvedImportTargetGroupId"
                    @busy-change="remoteImportBusy = $event"
                    @progress="updateRemoteImportProgress"
                    @started="startRemoteImportTracking"
                  />
                </div>

                <div v-else-if="importMode === 'sub2api'" class="space-y-3">
                  <RemoteAccountImportPanel
                    mode="sub2api"
                    external-tracking
                    :target-group-id="resolvedImportTargetGroupId"
                    @busy-change="remoteImportBusy = $event"
                    @progress="updateRemoteImportProgress"
                    @started="startRemoteImportTracking"
                  />
                </div>
              </div>
            </div>
    </ModalShell>

    <AccountOperationDrawer
      :open="showRefreshProgress"
      :title="refreshProgressTitle"
      :status-text="refreshProgressStatusText"
      :progress="refreshProgress"
      :percent="refreshProgressPercent"
      :events="accountOperationEvents"
      :can-stop="canStopRefreshProgress"
      :stop-requested="bulkStopRequested"
      :can-close="canCloseRefreshProgress"
      @stop="requestStopRefreshProgress"
      @close="closeRefreshProgress"
    />

    <AccountDeleteConfirmModal
      :open="deleteConfirmOpen"
      :request="deleteConfirmRequest"
      @confirm="confirmDeleteAction"
      @cancel="cancelDeleteAction"
    />

    <input ref="manualTokenFileInputRef" type="file" accept=".txt,text/plain" class="hidden" @change="handleManualTokenFileChange" />
    <input ref="accountFileInputRef" type="file" accept=".json,application/json" multiple class="hidden" @change="handleAccountFileChange" />
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { Icon } from '@iconify/vue'
import { Button, Checkbox, EmptyState, GroupedSelectMenu, Input, TableShell, ViewModeSwitch } from 'nanocat-ui'
import FilterToolbar from '@/components/ai/FilterToolbar.vue'
import FloatingActionMenu from '@/components/ai/FloatingActionMenu.vue'
import FormSection from '@/components/ai/FormSection.vue'
import ImportModePanel from '@/components/ai/ImportModePanel.vue'
import InfoCard from '@/components/ai/InfoCard.vue'
import ListPagination from '@/components/ai/ListPagination.vue'
import ModalBody from '@/components/ai/ModalBody.vue'
import ModalFooter from '@/components/ai/ModalFooter.vue'
import ModalHeader from '@/components/ai/ModalHeader.vue'
import ModalShell from '@/components/ai/ModalShell.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import PagePanel from '@/components/ai/PagePanel.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import StateBlock from '@/components/ai/StateBlock.vue'
import SurfaceBox from '@/components/ai/SurfaceBox.vue'
import type { Account } from '@/api/accounts'
import AccountCredentialSummaryCards from './accounts/AccountCredentialSummaryCards.vue'
import AccountDeleteConfirmModal from './accounts/AccountDeleteConfirmModal.vue'
import AccountGridCard from './accounts/AccountGridCard.vue'
import AccountImportTargetGroupField from './accounts/AccountImportTargetGroupField.vue'
import AccountOperationDrawer from './accounts/AccountOperationDrawer.vue'
import AccountSelectionBar from './accounts/AccountSelectionBar.vue'
import AccountTableRow from './accounts/AccountTableRow.vue'
import { useAccountsPage } from './accounts/useAccountsPage'
import { useListLayoutPreference } from '@/composables/useListLayoutPreference'
import { useAccountActionMenuRuntime } from './accounts/accountActionMenuRuntime'
import { useAccountRowWindow } from './accounts/useAccountRowWindow'
import {
  accountGroupLabel as buildAccountGroupLabel,
  accountGroupNameMap as buildAccountGroupNameMap,
  accountProxyText,
  accountStatusDetailText as buildAccountStatusDetailText,
  buildAccountGroupRows,
} from './accounts/viewUtils'

defineOptions({ name: 'Accounts' })

const RemoteAccountImportPanel = defineAsyncComponent(() => import('@/components/ai/RemoteAccountImportPanel.vue'))
// The account-test modal pulls in StudioMarkdownContent → markdown-it +
// highlight.js (~70KB gzipped). It used to be a static import rendered on
// every visit, so the whole pool page paid for it. Load it on first open only.
const AccountTestModal = defineAsyncComponent(() => import('./accounts/AccountTestModal.vue'))

const {
  loading,
  saving,
  showModal,
  showAccountTestModal,
  accountTestAccount,
  accountTestMode,
  accountTestModel,
  accountTestPrompt,
  accountTestRunning,
  accountTestResult,
  accountTestModelOptions,
  accountTestModelCatalogLoading,
  keyword,
  appliedKeyword,
  statusFilter,
  groupFilter,
  credentialFilter,
  searchToken,
  statusFilterOptions,
  groupFilterOptions,
  credentialFilterOptions,
  sortFilterOptions,
  sortFilter,
  editingId,
  accounts,
  accountListTotal,
  accountAllTotal,
  selectedCount,
  scopedSelectionActive,
  selectionScopeMode,
  allVisibleSelected,
  someVisibleSelected,
  allMatchingSelected,
  currentPage,
  pageSize,
  pageSizeOptions,
  pageSizeMax,
  setCustomPageSize,
  batchBusy,
  viewMode,
  syncingAccountIds,
  refreshingAccessTokenAccountIds,
  accountOperationBusy,
  importBusy,
  exportBusy,
  exportStatusText,
  showImportModal,
  importMode,
  importModeOptions,
  importTargetGroupValue,
  oauthEmailHint,
  oauthCallbackText,
  oauthSessionId,
  oauthAuthorizeUrl,
  oauthRedirectUriPrefix,
  manualTokenText,
  sessionJsonText,
  accountGroups,
  proxyGroups,
  accountGroupsLoading,
  accountGroupsError,
  showAccountGroupsModal,
  accountGroupSaving,
  editingAccountGroupId,
  accountGroupForm,
  accountGroupOptions,
  accountGroupProxyOptions,
  bindAccountGroupOptions,
  selectedBindGroupId,
  proxyTesting,
  proxyMode,
  accountGroupProxyMode,
  accountProxyModeOptions,
  proxyGroupOptions,
  selectedProxyGroupId,
  customProxyInput,
  selectedAccountGroupProxyGroupId,
  accountGroupCustomProxyInput,
  accountProxyPreview,
  accountGroupProxyPreview,
  summary,
  summaryLoading,
  summaryError,
  summaryActiveFilter,
  loadSummary,
  applySummaryCardFilter,
  activeFilterSummary,
  hasActiveFilters,
  loadError,
  retryLoad,
  showRefreshProgress,
  refreshProgressTitle,
  refreshProgress,
  refreshProgressPercent,
  refreshProgressStatusText,
  canStopRefreshProgress,
  canCloseRefreshProgress,
  bulkStopRequested,
  accountOperationEvents,
  restoredOperationNotice,
  form,
  visibleAccounts,
  loadData,
  loadAccountGroups,
  setViewMode,
  selection,
  toggleSelect,
  clearSelection,
  selectAllMatching,
  selectAllAccounts,
  toggleSelectAllVisible,
  setImportMode,
  openImportModal,
  closeImportModal,
  testAccountProxy,
  openAccountGroupsModal,
  closeAccountGroupsModal,
  resetAccountGroupForm,
  editAccountGroup,
  saveAccountGroup,
  deleteAccountGroup,
  setProxyMode,
  selectProxyGroup,
  setCustomProxyInput,
  setAccountGroupProxyMode,
  selectAccountGroupProxyGroup,
  setAccountGroupCustomProxyInput,
  importManualTokenText,
  importTokenTextFile,
  importSessionJson,
  startOAuthLogin,
  openOAuthAuthorizeUrl,
  copyOAuthAuthorizeUrl,
  finishOAuthLogin,
  importLocalAccountFiles,
  updateRemoteImportProgress,
  startRemoteImportTracking,
  requestStopRefreshProgress,
  closeRefreshProgress,
  openRefreshProgress,
  copyAccountCredential,
  openCreateModal,
  openEditModal,
  openAccountTest,
  closeAccountTest,
  setAccountTestMode,
  runAccountTest,
  closeModal,
  saveAccount,
  toggleEnabled,
  syncAccount,
  refreshAccessToken,
  removeAccount,
  runBulkAction,
  bindSelectedAccountsToGroup,
  exportAccounts,
  deleteConfirmOpen,
  deleteConfirmRequest,
  confirmDeleteAction,
  cancelDeleteAction,
} = useAccountsPage()

const { listLayoutMode, isWorkspaceLayout } = useListLayoutPreference()

watch(
  [showModal, showImportModal, showAccountGroupsModal, showAccountTestModal],
  ([accountModalOpen, importModalOpen, groupsModalOpen, testModalOpen]) => {
    if (!accountModalOpen && !importModalOpen && !groupsModalOpen && !testModalOpen) return
    if (canCloseRefreshProgress.value) closeRefreshProgress()
  },
)

const manualTokenFileInputRef = ref<HTMLInputElement | null>(null)
const accountFileInputRef = ref<HTMLInputElement | null>(null)
const remoteImportBusy = ref(false)
const accountToolbarMenuClass = 'shrink-0 whitespace-nowrap'
const accountToolbarButtonClass = 'shrink-0 whitespace-nowrap justify-between gap-2'
const accountStatusDetailCardClass = 'w-72 account-status-detail-card'
const accountToolbarSecondaryClass = `${accountToolbarButtonClass} text-muted-foreground`
const accountSourceOptions = [
  { label: 'Web', value: 'web' },
  { label: 'Codex', value: 'codex' },
] as const
const importModalBusy = computed(() => importBusy.value || remoteImportBusy.value)
const resolvedImportTargetGroupId = computed(() => (
  importTargetGroupValue.value === '__preserve__' ? null : importTargetGroupValue.value
))

const accountGroupNameMap = computed(() => buildAccountGroupNameMap(accountGroups.value))

const accountGroupRows = computed(() => buildAccountGroupRows(accountGroups.value))

function accountGroupLabel(groupId: string | undefined) {
  return buildAccountGroupLabel(groupId, accountGroupNameMap.value)
}

function accountStatusDetailText(item: Account) {
  return buildAccountStatusDetailText(item, accountGroupLabel, accountProxyText)
}

const accountPageRootRef = ref<HTMLElement | null>(null)

// 表格在自身滚动容器内窗口化渲染；行数很少时自动退化为整页渲染。
const {
  visibleRows: visibleAccountRows,
  topSpacerHeight,
  bottomSpacerHeight,
} = useAccountRowWindow({
  rows: visibleAccounts,
  containerRef: accountPageRootRef,
  refreshKey: computed(() => `${viewMode.value}:${listLayoutMode.value}`),
  active: computed(() => viewMode.value === 'list'),
})

const {
  accountEntryItems,
  exportMenuItems,
  batchMenuItems,
  batchMenuLabel,
  handleBatchAction,
  handleAccountEntryAction,
  handleExportAction,
} = useAccountActionMenuRuntime({
  selectedCount,
  accountAllTotal,
  accountMatchingTotal: accountListTotal,
  allMatchingSelected,
  accountGroupsLoading,
  bindAccountGroupOptions,
  selectedBindGroupId,
  openCreateModal,
  openImportModal,
  exportAccounts,
  runBulkAction,
  bindSelectedAccountsToGroup,
  selectAllAccounts,
  selectAllMatching,
  clearSelection,
})

function openManualTokenFile() {
  if (!manualTokenFileInputRef.value || importBusy.value) return
  manualTokenFileInputRef.value.value = ''
  manualTokenFileInputRef.value.click()
}

async function handleManualTokenFileChange(event: Event) {
  const target = event.target as HTMLInputElement | null
  const file = target?.files?.[0]
  await importTokenTextFile(file)
  if (target) target.value = ''
}

function openAccountFileDialog() {
  if (!accountFileInputRef.value || importBusy.value) return
  accountFileInputRef.value.value = ''
  accountFileInputRef.value.click()
}

async function handleAccountFileChange(event: Event) {
  const target = event.target as HTMLInputElement | null
  await importLocalAccountFiles(target?.files)
  if (target) target.value = ''
}

</script>

<style scoped>
.accounts-page :deep(tbody tr.account-row) {
  height: 64px;
}

.accounts-page :deep(tbody tr.account-row > td) {
  white-space: nowrap;
}

.accounts-toolbar {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.accounts-results {
  min-width: 0;
}

.accounts-error-bar,
.accounts-warning-bar,
.accounts-resume-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px 12px;
  border: 1px solid hsl(var(--border) / 0.82);
  border-radius: 12px;
  padding: 9px 12px;
  font-size: 12px;
  line-height: 1.5;
}

.accounts-error-bar {
  border-color: rgb(244 63 94 / 0.38);
  background: rgb(244 63 94 / 0.08);
  color: rgb(190 18 60);
}

.accounts-warning-bar {
  border-color: rgb(245 158 11 / 0.42);
  background: rgb(245 158 11 / 0.1);
  color: rgb(180 83 9);
}

.accounts-resume-bar {
  border-color: hsl(var(--primary) / 0.35);
  background: hsl(var(--primary) / 0.07);
  color: hsl(var(--foreground));
}

:global(.dark) .accounts-error-bar {
  border-color: rgb(251 113 133 / 0.45);
  background: rgb(136 19 55 / 0.22);
  color: rgb(253 164 175);
}

:global(.dark) .accounts-warning-bar {
  border-color: rgb(251 191 36 / 0.4);
  background: rgb(120 53 15 / 0.25);
  color: rgb(253 230 138);
}

.accounts-results-busy {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  border: 1px solid hsl(var(--border) / 0.9);
  border-radius: 10px;
  background: hsl(var(--card) / 0.96);
  padding: 6px 10px;
  font-size: 12px;
  color: hsl(var(--muted-foreground));
  box-shadow: 0 6px 18px rgba(15, 23, 42, 0.08);
  backdrop-filter: blur(6px);
}

.accounts-results--busy :deep(.table-shell),
.accounts-results--busy .accounts-card-results {
  opacity: 0.5;
  pointer-events: none;
  transition: opacity 0.15s ease;
}

.accounts-card-results--contained {
  max-height: min(36rem, 60dvh);
  overscroll-behavior: contain;
  scrollbar-gutter: stable;
}

@media (min-width: 1024px) {
  .accounts-card-results--contained {
    max-height: none;
  }
}

.accounts-toolbar-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.accounts-toolbar-row-main {
  justify-content: space-between;
}

.accounts-toolbar-row-actions {
  align-items: flex-start;
  justify-content: space-between;
  padding-top: 10px;
  border-top: 1px solid hsl(var(--border) / 0.62);
}

.accounts-toolbar-filters {
  min-width: min(100%, 34rem);
  flex: 1 1 34rem;
}

.accounts-toolbar-view {
  display: flex;
  min-height: 2rem;
  flex: 0 0 auto;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
}

.accounts-toolbar-group {
  min-width: 0;
}

.accounts-toolbar-action-cluster {
  display: flex;
  min-width: 0;
  flex: 1 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
}

.accounts-toolbar-group-ops {
  flex: 0 1 auto;
}

.accounts-toolbar-group-refresh {
  margin-left: auto;
  justify-content: flex-end;
}

@media (max-width: 900px) {
  .accounts-toolbar-view {
    width: 100%;
    justify-content: flex-start;
  }

  .accounts-toolbar-group-refresh {
    width: 100%;
    margin-left: 0;
    justify-content: flex-start;
  }
}
</style>
