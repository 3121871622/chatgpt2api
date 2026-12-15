import { ref, type ComputedRef, type Ref } from 'vue'

import { accountsApi, type Account, type AccountSelectionScope } from '@/api/accounts'
import { useConfirmDialog } from '@/composables/useConfirmDialog'
import { useToast } from '@/composables/useToast'
import { saveBlob } from '@/lib/downloads'

export type AccountExportScope = 'selected' | 'all'
export type AccountExportFormat = 'json' | 'zip' | 'txt'

type AccountExportRuntimeOptions = {
  accounts: Ref<Account[]>
  selectedCount: ComputedRef<number>
  selectionScope: ComputedRef<AccountSelectionScope>
  scopedSelectionActive: ComputedRef<boolean>
  accountAllTotal: Ref<number>
  accountListTotal: Ref<number>
  reconcileSelection: () => Promise<boolean>
  setError: (prefix: string, error: unknown, notify?: boolean) => void
}

function createExportFilename(extension: AccountExportFormat) {
  const now = new Date()
  const parts = [
    now.getFullYear(),
    String(now.getMonth() + 1).padStart(2, '0'),
    String(now.getDate()).padStart(2, '0'),
    '-',
    String(now.getHours()).padStart(2, '0'),
    String(now.getMinutes()).padStart(2, '0'),
    String(now.getSeconds()).padStart(2, '0'),
  ]
  return `accounts-export-${parts.join('')}.${extension}`
}

const EXPORT_FORMAT_LABELS: Record<AccountExportFormat, string> = {
  json: '完整 JSON',
  zip: '精简备份 (ZIP)',
  txt: 'TXT（仅 Token）',
}

function exportConfirmationMessage(
  format: AccountExportFormat,
  scopeLabel: string,
  count: number,
): string {
  if (format === 'json') {
    return `即将把${scopeLabel} ${count} 个账号导出为可再次导入的完整 JSON。文件包含账号凭据和配置，请只在可信环境保存。`
  }
  if (format === 'zip') {
    return `即将把${scopeLabel} ${count} 个账号导出为精简备份 (ZIP)：每个账号一个精简 JSON 文件，不含完整账号配置与元数据（仍包含 AT/RT 等凭据，请只在可信环境保存），适合轻量归档。`
  }
  return `即将把${scopeLabel} ${count} 个账号导出为 TXT（仅 Token）：每行一个 Access Token，不包含 RT、ID Token 和账号配置。`
}

export function useAccountExportRuntime(options: AccountExportRuntimeOptions) {
  const exportBusy = ref(false)
  const exportStatusText = ref('')
  const toast = useToast()
  const confirmDialog = useConfirmDialog()

  async function exportAccounts(
    scope: AccountExportScope,
    format: AccountExportFormat = 'json',
  ) {
    const exportAll = scope === 'all'
    if (!exportAll && options.scopedSelectionActive.value && !await options.reconcileSelection()) return
    const count = exportAll
      ? (options.accountAllTotal.value || options.accountListTotal.value || options.accounts.value.length)
      : options.selectedCount.value
    if (!count) {
      toast.warning(scope === 'selected' ? '请先选择要导出的账号' : '暂无可导出的账号')
      return
    }

    const formatLabel = EXPORT_FORMAT_LABELS[format]
    const scopeLabel = exportAll ? '全部' : '选中'
    const confirmed = await confirmDialog.ask({
      title: `导出${scopeLabel}账号`,
      message: exportConfirmationMessage(format, scopeLabel, count),
      confirmText: `导出 ${formatLabel}`,
      cancelText: '取消',
    })
    if (!confirmed) return

    exportBusy.value = true
    exportStatusText.value = `正在准备导出${formatLabel}（${scopeLabel} ${count} 个）…`
    try {
      const target: AccountSelectionScope = exportAll ? { mode: 'all' } : options.selectionScope.value
      const result = await accountsApi.exportAccounts(target, format)
      saveBlob(result.blob, createExportFilename(format))
      const skippedText = result.skipped > 0 ? `，跳过 ${result.skipped} 个` : ''
      toast.success(`已导出 ${result.exported} 个账号${skippedText} · ${formatLabel}`)
    } catch (error) {
      options.setError('导出失败', error)
    } finally {
      exportBusy.value = false
      exportStatusText.value = ''
    }
  }

  return {
    exportBusy,
    exportStatusText,
    exportAccounts,
  }
}
