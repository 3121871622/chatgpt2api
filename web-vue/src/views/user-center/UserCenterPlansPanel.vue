<template>
  <div class="space-y-4">
    <PanelHeader title="套餐" align="start">
      <template #copy>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">
          维护用户可订阅的套餐：价格与赠送额度按元填写、按分保存；折扣以 bp 存储（10000 bp = 原价 / 1 倍，9000 bp = 9 折）。
        </p>
      </template>
      <template #actions>
        <Button size="sm" variant="outline" :disabled="loading" @click="reload">
          {{ loading ? '刷新中...' : '刷新' }}
        </Button>
        <Button size="sm" variant="primary" @click="openCreate">新建套餐</Button>
      </template>
    </PanelHeader>

    <CalloutBox v-if="error" tone="error" size="sm">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <span class="min-w-0 break-words">{{ error }}</span>
        <Button size="xs" variant="outline" :disabled="loading" @click="reload">重试</Button>
      </div>
    </CalloutBox>

    <TableShell
      unframed
      hover-rows
      sticky-header
      scroll-mode="page"
      :loading="loading && plans.length === 0"
      loading-title="正在加载套餐"
      loading-description="读取套餐、价格与折扣配置。"
      :show-empty="!loading && plans.length === 0"
      :empty-colspan="7"
      :empty-title="error ? '套餐加载失败' : '暂无套餐'"
      :empty-description="error || '新建套餐后，用户可在用户端订阅。'"
      table-class="w-full min-w-[1060px] text-left text-sm"
      head-class="normal-case tracking-normal"
    >
      <template #head>
        <tr>
          <th class="py-3 pl-4 pr-4">套餐</th>
          <th class="py-3 pr-4">价格</th>
          <th class="py-3 pr-4">时长</th>
          <th class="py-3 pr-4">折扣</th>
          <th class="py-3 pr-4">赠送额度</th>
          <th class="py-3 pr-4">状态</th>
          <th class="py-3 pl-4 pr-4 text-right">操作</th>
        </tr>
      </template>

      <tr v-for="plan in plans" :key="plan.id" class="border-t border-border">
        <td class="py-3 pl-4 pr-4 align-top">
          <p class="font-medium text-foreground">{{ plan.name || plan.code }}</p>
          <p class="mt-0.5 font-mono text-[11px] text-muted-foreground">{{ plan.code }}</p>
          <p v-if="plan.description" class="mt-1 max-w-[26rem] break-words text-xs text-muted-foreground">{{ plan.description }}</p>
        </td>
        <td class="whitespace-nowrap py-3 pr-4 align-top">
          <span class="font-mono font-medium text-foreground">{{ formatPriceYuan(plan.price_cents) }}</span>
          <span class="ml-1 text-xs text-muted-foreground">元</span>
        </td>
        <td class="whitespace-nowrap py-3 pr-4 align-top">
          <span class="font-mono text-foreground">{{ plan.duration_days }}</span>
          <span class="ml-1 text-xs text-muted-foreground">天</span>
        </td>
        <td class="py-3 pr-4 align-top">
          <p class="whitespace-nowrap font-medium text-foreground">{{ formatMultiplier(plan.discount_bp ?? 10000) }}</p>
          <p class="mt-0.5 text-[11px] text-muted-foreground">{{ plan.discount_bp ?? 10000 }} bp</p>
        </td>
        <td class="whitespace-nowrap py-3 pr-4 align-top">
          <span class="font-mono text-foreground">{{ formatPriceYuan(plan.included_cents ?? 0) }}</span>
          <span class="ml-1 text-xs text-muted-foreground">元</span>
        </td>
        <td class="py-3 pr-4 align-top">
          <StateBadge :tone="plan.enabled === false ? 'muted' : 'success'" size="xs" shape="rounded">
            {{ plan.enabled === false ? '已停用' : '启用中' }}
          </StateBadge>
        </td>
        <td class="py-3 pl-4 pr-4 align-top">
          <div class="flex flex-wrap justify-end gap-1.5">
            <Button size="xs" variant="outline" @click="openEdit(plan)">编辑</Button>
            <Button
              size="xs"
              variant="outline"
              root-class="text-rose-600"
              :disabled="deletingId === plan.id"
              @click="removePlan(plan)"
            >
              {{ deletingId === plan.id ? '删除中...' : '删除' }}
            </Button>
          </div>
        </td>
      </tr>

      <template #footer>
        <div class="pt-1 text-xs text-muted-foreground">共 {{ plans.length }} 个套餐</div>
      </template>
    </TableShell>

    <UserCenterFormModal
      :open="modalOpen"
      :title="editingPlan ? '编辑套餐' : '新建套餐'"
      subtitle="价格与赠送额度按元填写（最多两位小数）；折扣 10000 bp = 原价。"
      :busy="saving"
      busy-text="保存中..."
      confirm-text="保存"
      @close="closeModal"
      @save="savePlan"
    >
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="套餐编码" required hint="唯一标识，字母或数字开头，可含点、下划线和连字符，最多 64 位。">
          <Input v-model="form.code" block placeholder="monthly-pro" root-class="font-mono" />
        </FormField>
        <FormField label="套餐名称" required>
          <Input v-model="form.name" block placeholder="月度会员" />
        </FormField>
      </div>
      <FormField label="描述" hint="可选，显示给用户端。">
        <Input v-model="form.description" block placeholder="例如：每月 30 天，调用享 9 折" />
      </FormField>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="套餐价格（元）" required hint="以元填写，后台换算为分；0 表示免费。">
          <Input v-model="form.priceYuan" block type="number" min="0" step="0.01" placeholder="例如 19.9" root-class="font-mono" />
        </FormField>
        <FormField label="有效期（天）" required hint="正整数，例如 30。">
          <Input v-model="form.durationDays" block type="number" min="1" step="1" placeholder="30" root-class="font-mono" />
        </FormField>
      </div>
      <div class="grid gap-3 sm:grid-cols-2">
        <FormField label="折扣（bp）" hint="10000 = 原价；9000 = 9 折；9500 = 9.5 折。">
          <Input v-model="form.discountBp" block type="number" min="0" step="100" placeholder="10000" root-class="font-mono" />
        </FormField>
        <FormField label="赠送额度（元）" hint="订阅成功后发放到钱包；0 表示不赠送。">
          <Input v-model="form.includedYuan" block type="number" min="0" step="0.01" placeholder="0" root-class="font-mono" />
        </FormField>
      </div>
      <p class="text-xs text-muted-foreground">当前折扣：{{ discountPreview }}</p>
    </UserCenterFormModal>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Button, CalloutBox, FormField, Input, TableShell } from 'nanocat-ui'
import type { AdminPlan, AdminPlanPayload } from '@/api/userCenterAdmin'
import { userCenterAdminApi } from '@/api/userCenterAdmin'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import StateBadge from '@/components/ai/StateBadge.vue'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { errorMessage } from '@/lib/errorMessage'
import UserCenterFormModal from '@/views/user-center/UserCenterFormModal.vue'
import {
  centsToYuanInput,
  formatMultiplier,
  formatPriceYuan,
  parseYuanToCents,
} from '@/views/user-center/userCenterFormat'

const toast = useToast()
const confirmDialog = useConfirmDialog()

const plans = ref<AdminPlan[]>([])
const loading = ref(false)
const error = ref('')
const modalOpen = ref(false)
const editingPlan = ref<AdminPlan | null>(null)
const saving = ref(false)
const deletingId = ref<number | null>(null)
const form = reactive({
  code: '',
  name: '',
  description: '',
  priceYuan: '',
  durationDays: '30',
  discountBp: '10000',
  includedYuan: '0',
})

const discountPreview = computed(() => {
  const raw = form.discountBp.trim()
  if (!/^\d+$/.test(raw)) return '折扣需填写非负整数 bp（10000 = 原价）'
  return `${formatMultiplier(Number(raw))}（${raw} bp）`
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    plans.value = await userCenterAdminApi.listPlans()
  } catch (err) {
    error.value = errorMessage(err, '套餐加载失败')
    toast.error(error.value)
  } finally {
    loading.value = false
  }
}

function reload() {
  return load()
}

function openCreate() {
  editingPlan.value = null
  form.code = ''
  form.name = ''
  form.description = ''
  form.priceYuan = ''
  form.durationDays = '30'
  form.discountBp = '10000'
  form.includedYuan = '0'
  modalOpen.value = true
}

function openEdit(plan: AdminPlan) {
  editingPlan.value = plan
  form.code = plan.code || ''
  form.name = plan.name || ''
  form.description = plan.description || ''
  form.priceYuan = centsToYuanInput(plan.price_cents)
  form.durationDays = String(plan.duration_days ?? 30)
  form.discountBp = String(plan.discount_bp ?? 10000)
  form.includedYuan = centsToYuanInput(plan.included_cents ?? 0)
  modalOpen.value = true
}

function closeModal() {
  if (saving.value) return
  modalOpen.value = false
  editingPlan.value = null
}

async function savePlan() {
  const code = form.code.trim()
  const name = form.name.trim()
  if (!code) {
    toast.error('请填写套餐编码')
    return
  }
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(code)) {
    toast.error('套餐编码只能包含字母、数字、点、下划线和连字符，且以字母或数字开头（最多 64 位）')
    return
  }
  if (!name) {
    toast.error('请填写套餐名称')
    return
  }
  const priceCents = parseYuanToCents(form.priceYuan)
  if (priceCents === null || priceCents < 0) {
    toast.error('套餐价格格式不正确：请输入非负元金额，最多两位小数')
    return
  }
  const durationRaw = form.durationDays.trim()
  const duration = Number(durationRaw)
  if (!/^\d+$/.test(durationRaw) || !Number.isSafeInteger(duration) || duration < 1) {
    toast.error('有效期必须是正整数天数（例如 30）')
    return
  }
  if (duration > 3650) {
    toast.error('有效期不能超过 3650 天')
    return
  }
  const discountRaw = form.discountBp.trim()
  const discount = Number(discountRaw)
  if (!/^\d+$/.test(discountRaw) || !Number.isSafeInteger(discount) || discount < 0) {
    toast.error('折扣必须是非负整数 bp（10000 = 原价）')
    return
  }
  if (discount > 100000) {
    toast.error('折扣必须在 0 到 100000 bp 之间')
    return
  }
  const includedCents = parseYuanToCents(form.includedYuan)
  if (includedCents === null || includedCents < 0) {
    toast.error('赠送额度格式不正确：请输入非负元金额，最多两位小数')
    return
  }
  const description = form.description.trim()
  saving.value = true
  try {
    if (editingPlan.value) {
      const updatePayload: Partial<AdminPlanPayload> = {
        name,
        description,
        price_cents: priceCents,
        duration_days: duration,
        discount_bp: discount,
        included_cents: includedCents,
      }
      if (code !== editingPlan.value.code) updatePayload.code = code
      await userCenterAdminApi.updatePlan(editingPlan.value.id, updatePayload)
      toast.success('套餐已更新')
    } else {
      await userCenterAdminApi.createPlan({
        code,
        name,
        description,
        price_cents: priceCents,
        duration_days: duration,
        discount_bp: discount,
        included_cents: includedCents,
      })
      toast.success('套餐已创建')
    }
    modalOpen.value = false
    editingPlan.value = null
    await load()
  } catch (err) {
    toast.error(errorMessage(err, editingPlan.value ? '更新套餐失败' : '创建套餐失败'))
  } finally {
    saving.value = false
  }
}

async function removePlan(plan: AdminPlan) {
  if (deletingId.value !== null) return
  const confirmed = await confirmDialog.ask({
    title: '删除套餐',
    message: `确定删除套餐「${plan.name || plan.code}」吗？若有用户订阅引用该套餐，后端会拒绝删除；删除后不可恢复。`,
    confirmText: '删除',
    cancelText: '取消',
  })
  if (!confirmed) return
  deletingId.value = plan.id
  try {
    await userCenterAdminApi.deletePlan(plan.id)
    toast.success('套餐已删除')
    await load()
  } catch (err) {
    toast.error(errorMessage(err, '删除套餐失败'))
  } finally {
    deletingId.value = null
  }
}

onMounted(() => {
  void load()
})
</script>
