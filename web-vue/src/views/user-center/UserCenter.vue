<template>
  <div class="user-center-page">
    <PagePanel class="user-center-panel space-y-5">
      <PanelHeader title="用户中心" align="start">
        <template #copy>
          <p class="mt-1 max-w-4xl text-xs leading-5 text-muted-foreground">
            管理用户账号、分组倍率、模型价格、套餐、充值订单、支付、邮件通知和用户端入口。价格按「元」填写，后台按「分」保存：0.1 元 = 10 分。
          </p>
        </template>
      </PanelHeader>

      <ConsoleSegmentedTabs v-model="activeTab" :options="tabs" aria-label="用户中心功能" wrap />

      <UserCenterUsersPanel v-if="activeTab === 'users'" />
      <UserCenterUserLogsPanel v-else-if="activeTab === 'user-logs'" />
      <UserCenterGroupsPanel v-else-if="activeTab === 'groups'" />
      <UserCenterModelPricesPanel v-else-if="activeTab === 'model-prices'" />
      <UserCenterModelVendorsPanel v-else-if="activeTab === 'model-vendors'" />
      <UserCenterWorkshopPanel v-else-if="activeTab === 'workshop'" />
      <UserCenterPlansPanel v-else-if="activeTab === 'plans'" />
      <UserCenterOrdersPanel v-else-if="activeTab === 'orders'" />
      <UserCenterReferralsPanel v-else-if="activeTab === 'referrals'" />
      <UserCenterPaymentSettingsPanel v-else-if="activeTab === 'payment'" />
      <UserCenterEmailSettingsPanel v-else-if="activeTab === 'email'" />
      <UserCenterPortalSettingsPanel v-else-if="activeTab === 'portal'" />
    </PagePanel>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import type { SegmentedOption } from 'nanocat-ui'
import ConsoleSegmentedTabs from '@/components/ai/ConsoleSegmentedTabs.vue'
import PagePanel from '@/components/ai/PagePanel.vue'
import PanelHeader from '@/components/ai/PanelHeader.vue'
import UserCenterEmailSettingsPanel from '@/views/user-center/UserCenterEmailSettingsPanel.vue'
import UserCenterGroupsPanel from '@/views/user-center/UserCenterGroupsPanel.vue'
import UserCenterModelPricesPanel from '@/views/user-center/UserCenterModelPricesPanel.vue'
import UserCenterModelVendorsPanel from '@/views/user-center/UserCenterModelVendorsPanel.vue'
import UserCenterOrdersPanel from '@/views/user-center/UserCenterOrdersPanel.vue'
import UserCenterPaymentSettingsPanel from '@/views/user-center/UserCenterPaymentSettingsPanel.vue'
import UserCenterPlansPanel from '@/views/user-center/UserCenterPlansPanel.vue'
import UserCenterPortalSettingsPanel from '@/views/user-center/UserCenterPortalSettingsPanel.vue'
import UserCenterReferralsPanel from '@/views/user-center/UserCenterReferralsPanel.vue'
import UserCenterUserLogsPanel from '@/views/user-center/UserCenterUserLogsPanel.vue'
import UserCenterUsersPanel from '@/views/user-center/UserCenterUsersPanel.vue'
import UserCenterWorkshopPanel from '@/views/user-center/UserCenterWorkshopPanel.vue'

const tabs: SegmentedOption[] = [
  { value: 'users', label: '用户管理' },
  { value: 'user-logs', label: '用户调用日志' },
  { value: 'groups', label: '用户分组' },
  { value: 'model-prices', label: '模型价格' },
  { value: 'model-vendors', label: '模型供应商' },
  { value: 'workshop', label: '创意工坊' },
  { value: 'plans', label: '套餐' },
  { value: 'orders', label: '充值订单' },
  { value: 'referrals', label: '邀请管理' },
  { value: 'payment', label: '支付设置' },
  { value: 'email', label: '邮件通知' },
  { value: 'portal', label: '用户端设置' },
]

const activeTab = ref('users')
</script>
