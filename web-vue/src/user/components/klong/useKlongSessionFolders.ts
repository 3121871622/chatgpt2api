/**
 * Klong 历史会话文件夹的响应式本地状态（按登录 uid 分桶）。
 *
 * 文件夹列表是本机数据，读写在 `qm_klong_session_folders_v1@<uid>`；uid 变化
 * （登录 / 登出 / 切账号）时同步重载，渲染下一帧前已经换成新账号的列表，不会
 * 把上一个账号的文件夹画到新账号上。localStorage 写失败只置 `writeFailed`，
 * 内存里的列表仍可正常操作。
 */
import { ref, watch } from 'vue'
import {
  readKlongSessionFolders,
  writeKlongSessionFolders,
  type KlongSessionFolder,
} from './klongSessionFolders'

export function useKlongSessionFolders(userId: () => string | null | undefined) {
  const folders = ref<KlongSessionFolder[]>([])
  const writeFailed = ref(false)

  function reload(): void {
    folders.value = readKlongSessionFolders(userId())
    writeFailed.value = false
  }

  // sync：账号切换先换桶再渲染，旧账号的文件夹不会短暂出现在新账号下。
  watch(() => String(userId() ?? ''), () => reload(), { immediate: true, flush: 'sync' })

  function persist(): boolean {
    const persisted = writeKlongSessionFolders(folders.value, userId())
    writeFailed.value = !persisted
    return persisted
  }

  return { folders, writeFailed, reload, persist }
}
