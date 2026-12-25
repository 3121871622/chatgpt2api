<template>
  <div class="user-settings-page">
    <PagePanel class="min-w-0 space-y-5">
      <div class="rounded-xl border border-border bg-muted/20 px-4 py-3">
        <p class="text-sm font-medium text-foreground">{{ currentSection.label }}</p>
        <p class="mt-1 text-xs leading-5 text-muted-foreground">{{ currentSection.description }}</p>
      </div>

      <UserCenterModelPricesPanel v-if="section === 'model-prices'" />
      <UserCenterGroupsPanel v-else-if="section === 'groups'" />
      <UserSettingsGroupSpecialRatesPanel v-else-if="section === 'group-special-rates'" />
      <UserSettingsUserRatesPanel v-else-if="section === 'user-rates'" />
      <UserSettingsTopupRatesPanel v-else-if="section === 'topup-rates'" />
      <UserSettingsPromotionsPanel v-else-if="section === 'promotions'" />
      <UserCenterPlansPanel v-else-if="section === 'plans'" />
      <UserSettingsRedemptionsPanel v-else-if="section === 'redemptions'" />
      <UserSettingsDefaultGroupPanel v-else-if="section === 'default-group'" />
      <UserCenterEmailSettingsPanel v-else-if="section === 'email'" />
      <UserCenterPaymentSettingsPanel v-else-if="section === 'payment'" />
      <UserSettingsVerificationPanel v-else-if="section === 'verification'" />
      <UserSettingsRegistrationPanel v-else-if="section === 'registration'" />
      <UserSettingsNotificationPanel v-else-if="section === 'notifications'" />
      <UserSettingsAnnouncementsPanel v-else-if="section === 'announcements'" />
      <UserCenterPortalSettingsPanel v-else-if="section === 'portal'" />
      <UserSettingsAuditLogsPanel v-else-if="section === 'audit-logs'" />
    </PagePanel>
  </div>
</template>

<script setup lang="ts">
import { computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import PagePanel from '@/components/ai/PagePanel.vue'
import UserCenterEmailSettingsPanel from '@/views/user-center/UserCenterEmailSettingsPanel.vue'
import UserCenterGroupsPanel from '@/views/user-center/UserCenterGroupsPanel.vue'
import UserCenterModelPricesPanel from '@/views/user-center/UserCenterModelPricesPanel.vue'
import UserCenterPaymentSettingsPanel from '@/views/user-center/UserCenterPaymentSettingsPanel.vue'
import UserCenterPlansPanel from '@/views/user-center/UserCenterPlansPanel.vue'
import UserCenterPortalSettingsPanel from '@/views/user-center/UserCenterPortalSettingsPanel.vue'
import UserSettingsAnnouncementsPanel from '@/views/user-settings/UserSettingsAnnouncementsPanel.vue'
import UserSettingsAuditLogsPanel from '@/views/user-settings/UserSettingsAuditLogsPanel.vue'
import UserSettingsDefaultGroupPanel from '@/views/user-settings/UserSettingsDefaultGroupPanel.vue'
import UserSettingsGroupSpecialRatesPanel from '@/views/user-settings/UserSettingsGroupSpecialRatesPanel.vue'
import UserSettingsNotificationPanel from '@/views/user-settings/UserSettingsNotificationPanel.vue'
import UserSettingsRedemptionsPanel from '@/views/user-settings/UserSettingsRedemptionsPanel.vue'
import UserSettingsRegistrationPanel from '@/views/user-settings/UserSettingsRegistrationPanel.vue'
import UserSettingsTopupRatesPanel from '@/views/user-settings/UserSettingsTopupRatesPanel.vue'
import UserSettingsPromotionsPanel from '@/views/user-settings/UserSettingsPromotionsPanel.vue'
import UserSettingsUserRatesPanel from '@/views/user-settings/UserSettingsUserRatesPanel.vue'
import UserSettingsVerificationPanel from '@/views/user-settings/UserSettingsVerificationPanel.vue'

const groups = [
  {
    key: 'account',
    label: '用户与认证',
    items: [
      {
        value: 'registration',
        label: '注册设置',
        description: '注册开关、邮箱验证码注册、邮箱域名/别名限制、密码最短长度与会话有效期。',
      },
      {
        value: 'verification',
        label: '行为验证',
        description: '选择极验 4、极验 3 或 Cloudflare Turnstile，配置验证方式、密钥与保护场景。',
      },
      {
        value: 'default-group',
        label: '用户默认分组',
        description: '选择新注册用户自动加入的分组；修改不会影响已有用户。',
      },
    ],
  },
  {
    key: 'pricing',
    label: '计费与定价',
    items: [
      {
        value: 'model-prices',
        label: '模型价格',
        description: '维护模型价格、计费单位、启用状态与备注；token 按每 1M tokens 计价。',
      },
      {
        value: 'groups',
        label: '用户分组',
        description: '维护分组名称、价格倍率（直接填数字）、可见模型与启用状态。',
      },
      {
        value: 'group-special-rates',
        label: '分组特殊倍率',
        description: '为指定用户分组下的指定模型设置叠加倍率（分组倍率 × 特殊倍率）。',
      },
      {
        value: 'user-rates',
        label: '用户专属倍率',
        description: '为单个用户设置覆盖分组倍率的个人倍率；分组特殊倍率继续叠加。',
      },
      {
        value: 'topup-rates',
        label: '充值倍率',
        description: '设置各用户分组充值到账的倍率，例如 0.95 表示充值 100 元到账 95 元。',
      },
      {
        value: 'promotions',
        label: '免费活动',
        description: '设置限时免费活动：单个模型或整分组模型在指定时间内免费，到期自动恢复原价。',
      },
      {
        value: 'plans',
        label: '套餐设置',
        description: '维护套餐价格、有效期、折扣与赠送额度。',
      },
      {
        value: 'redemptions',
        label: '兑换码',
        description: '批量生成、停用和删除一次性钱包兑换码。',
      },
    ],
  },
  {
    key: 'payment',
    label: '支付与通知',
    items: [
      {
        value: 'payment',
        label: '支付配置',
        description: '选择支付模式，配置易支付网关、商户号、回调地址、通道、最低充值金额与快捷充值面额。',
      },
      {
        value: 'email',
        label: '邮箱配置',
        description: '配置 SMTP 发信主机、账号、密码、发件人与站点地址，并可发送测试邮件。',
      },
      {
        value: 'notifications',
        label: '通知配置',
        description: '控制哪些事件发送邮件通知：注册欢迎、充值到账、订阅开始与邮箱验证码。',
      },
    ],
  },
  {
    key: 'portal',
    label: '用户端与审计',
    items: [
      {
        value: 'announcements',
        label: '公告管理',
        description: '发布、编辑、置顶或停用用户端概览页公告。',
      },
      {
        value: 'portal',
        label: '用户端设置',
        description: '设置用户端入口路径、是否启用与用户端入口开关。',
      },
      {
        value: 'audit-logs',
        label: '审计日志',
        description: '查看管理员对用户中心的写操作及用户兑换码入账记录。',
      },
    ],
  },
] as const

type SettingsValue = (typeof groups)[number]['items'][number]['value']
const sections = groups.flatMap((group) => group.items.map((item) => ({ ...item, group: group.label })))
const values = new Set(sections.map((item) => item.value as string))
const defaultSection: SettingsValue = 'model-prices'

const route = useRoute()
const router = useRouter()
const section = computed<SettingsValue>(() => {
  const raw = Array.isArray(route.params.section) ? route.params.section[0] : route.params.section
  if (raw && values.has(String(raw))) return raw as SettingsValue
  return defaultSection
})
const currentSection = computed(() => sections.find((item) => item.value === section.value) || sections[0])

watch(
  () => route.params.section,
  () => {
    const raw = Array.isArray(route.params.section) ? route.params.section[0] : route.params.section
    if (!raw || !values.has(String(raw))) {
      void router.replace({ name: 'user-settings', params: { section: defaultSection } })
    }
  },
  { immediate: true },
)
</script>

<style scoped>
.user-settings-layout {
  display: grid;
  gap: 16px;
  align-items: start;
  grid-template-columns: minmax(0, 1fr);
}
.user-settings-nav {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 18px;
  padding: 12px;
  border: 1px solid hsl(var(--border));
  border-radius: 14px;
  background: hsl(var(--card));
}
.user-settings-nav__group {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 120px;
}
.user-settings-nav__label {
  margin: 0 0 3px;
  padding: 3px 8px;
  color: hsl(var(--muted-foreground));
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.user-settings-nav__item {
  display: block;
  padding: 5px 8px;
  border-radius: 7px;
  color: hsl(var(--muted-foreground));
  font-size: 12px;
  line-height: 1.4;
  text-decoration: none;
  transition: background-color 0.15s ease, color 0.15s ease;
}
.user-settings-nav__item:hover {
  background: hsl(var(--secondary) / 0.55);
  color: hsl(var(--foreground));
}
.user-settings-nav__item.is-active {
  background: hsl(var(--primary) / 0.08);
  color: hsl(var(--foreground));
  font-weight: 600;
}
@media (min-width: 1100px) {
  .user-settings-layout {
    grid-template-columns: 210px minmax(0, 1fr);
  }
  .user-settings-nav {
    position: sticky;
    top: 16px;
    flex-direction: column;
    gap: 14px;
    max-height: calc(100vh - 32px);
    overflow-y: auto;
  }
  .user-settings-nav__group {
    min-width: 0;
  }
}
</style>
