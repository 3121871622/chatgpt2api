<script setup lang="ts">
import { onMounted, ref } from 'vue'
import PageHead from '../components/PageHead.vue'
import StateBox from '../components/StateBox.vue'
import ToneBadge from '../components/ToneBadge.vue'
import UiIcon from '../components/UiIcon.vue'
import { auditApi, errorMessage } from '../api'
import type { AuditLogItem } from '../types'
import { formatDateTime } from '../format'

const items = ref<AuditLogItem[]>([])
const loading = ref(true)
const error = ref('')

const ACTION_LABELS: Record<string, string> = {
  'user.register': '注册',
  'user.login': '登录',
  'user.login_2fa': '两步验证登录',
  'user.login_passkey': '通行密钥登录',
  'user.logout': '退出登录',
  'user.profile_update': '修改个人资料',
  'user.key_create': '创建 API 密钥',
  'user.key_update': '更新 API 密钥',
  'user.key_delete': '删除 API 密钥',
  'user.password_changed': '修改登录密码',
  'user.password_reset': '重置登录密码',
  'user.checkin': '每日签到',
  'redemption.redeem': '兑换码兑换',
  'user.secondary_password_set': '设置二级密码',
  'user.secondary_password_changed': '修改二级密码',
  'user.secondary_password_updated': '更新二级密码',
  'user.secondary_password_disabled': '关闭二级密码',
  'user.two_factor_enabled': '开启两步验证',
  'user.two_factor_disabled': '关闭两步验证',
  'user.passkey_added': '添加通行密钥',
  'user.passkey_deleted': '删除通行密钥',
  'user.session_revoked': '注销登录会话',
  'user.sessions_revoked': '注销其他登录会话',
}

function actionLabel(action: string | undefined): string {
  const key = action || ''
  return ACTION_LABELS[key] || key || '账户操作'
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    items.value = (await auditApi.list(100)).items ?? []
  } catch (err) {
    error.value = errorMessage(err, '审计日志加载失败')
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="up-view">
    <PageHead eyebrow="ACCOUNT ACTIVITY" title="审计日志">
      <template #actions>
        <button
          type="button"
          class="up-iconbtn up-iconbtn--bordered"
          :aria-label="loading ? '正在刷新' : '刷新审计日志'"
          :title="loading ? '正在刷新' : '刷新'"
          :disabled="loading"
          @click="load"
        >
          <UiIcon name="refresh" :size="16" />
        </button>
      </template>
      查看登录、安全设置、API 密钥与钱包等账户操作记录（最多显示最新 100 条）。
    </PageHead>

    <section class="up-card up-card--flush" aria-label="审计日志列表">
      <div v-if="loading && !items.length" class="up-pad16">正在加载审计日志…</div>
      <StateBox
        v-else-if="error && !items.length"
        tone="error"
        title="无法加载审计日志"
        :message="error"
        class="up-margin16"
      >
        <button type="button" class="up-btn up-btn--sm" @click="load">重试</button>
      </StateBox>
      <StateBox
        v-else-if="!items.length"
        title="暂无审计记录"
        message="登录、修改密码、创建或修改 API 密钥、账户安全设置等操作会显示在这里。"
        class="up-margin16"
      />
      <div v-else class="up-tablewrap up-tablewrap--plain">
        <div v-if="error" class="up-alert up-alert--warning up-margin16" role="status">
          <UiIcon name="alert" :size="16" />
          <div class="up-alert__body">审计日志可能不是最新：{{ error }}</div>
        </div>
        <table class="up-table">
          <thead>
            <tr>
              <th scope="col">时间</th>
              <th scope="col">操作</th>
              <th scope="col">详情</th>
              <th scope="col">IP</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id">
              <td data-label="时间" class="up-nowrap">
                <div class="up-tdvalue">{{ formatDateTime(item.created_at) }}</div>
              </td>
              <td data-label="操作">
                <div class="up-tdvalue"><ToneBadge tone="info" :label="actionLabel(item.action)" /></div>
              </td>
              <td data-label="详情">
                <div class="up-tdvalue up-break">{{ item.summary || '—' }}</div>
              </td>
              <td data-label="IP">
                <div class="up-tdvalue up-mono up-break">{{ item.ip || '未记录' }}</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>
