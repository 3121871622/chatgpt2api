<template>
  <div class="up-field up-groupselect">
    <label :for="selectId" class="up-label up-groupselect__label">使用分组</label>
    <select
      :id="selectId"
      class="up-input up-groupselect__select"
      :value="selectedValue"
      :disabled="isDisabled"
      :aria-busy="switching"
      :aria-describedby="hintId"
      @change="onChange"
    >
      <option v-if="!groups.length" value="">
        {{ loading ? '正在读取分组…' : (error ? '分组暂不可用' : '暂无可用分组') }}
      </option>
      <option v-for="group in groups" :key="group.id" :value="String(group.id)">
        {{ pricingGroupOptionLabel(group) }}
      </option>
    </select>
    <p v-if="error" :id="hintId" class="up-field__hint up-groupselect__hint is-error" role="alert">
      {{ error }}
      <button v-if="!groups.length" type="button" class="up-linkbtn" :disabled="loading" @click="retry">重试</button>
    </p>
    <p v-else-if="switching" :id="hintId" class="up-field__hint up-groupselect__hint" role="status">
      正在切换分组并刷新模型…
    </p>
    <p v-else-if="loading && !groups.length" :id="hintId" class="up-field__hint up-groupselect__hint" role="status">
      正在读取可选分组…
    </p>
    <p v-else-if="loaded && !groups.length" :id="hintId" class="up-field__hint up-groupselect__hint">
      当前没有可选分组，请联系管理员启用分组。
    </p>
    <p v-else :id="hintId" class="up-field__hint up-groupselect__hint">
      当前：{{ currentGroupText }} · 切换后自动刷新本页模型
    </p>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, useId } from 'vue'
import { pricingGroupOptionLabel, useCreativeGroups } from '../composables/useCreativeGroups'

const selectId = `creative-group-select-${useId()}`
const hintId = `${selectId}-hint`

const {
  groups,
  currentGroupId,
  currentGroupText,
  loading,
  loaded,
  switching,
  error,
  loadGroups,
  selectGroup,
} = useCreativeGroups()

const selectedValue = computed(() => (currentGroupId.value == null ? '' : String(currentGroupId.value)))
const isDisabled = computed(() => loading.value || switching.value || !groups.value.length)

async function onChange(event: Event): Promise<void> {
  const el = event.target as HTMLSelectElement
  const nextId = Number(el.value)
  if (!nextId || nextId === currentGroupId.value) return
  const ok = await selectGroup(nextId)
  if (!ok) {
    // The native select keeps the user's attempted value after a rejected
    // change; put it back so it never disagrees with the backend group.
    el.value = currentGroupId.value == null ? '' : String(currentGroupId.value)
  }
}

function retry(): void {
  void loadGroups(true)
}

onMounted(() => {
  void loadGroups(true)
})
</script>

<style scoped>
.up-groupselect { gap: 5px; min-width: 0; }
.up-groupselect__select { cursor: pointer; }
.up-groupselect__select:disabled { cursor: not-allowed; }
.up-groupselect__hint { margin: 0; color: hsl(var(--muted-foreground)); font-size: 11px; line-height: 1.5; }
.up-groupselect__hint.is-error { color: hsl(var(--danger)); }
</style>
