import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import {
  collectImageFiles,
  directoryNamesFromTransfer,
  isImageDragEvent,
  type ImageDropCollection,
} from './imageDrop'

export interface UseImageFileDropOptions {
  /** Views pass their generation/busy guards here; the overlay stays hidden while false. */
  enabled?: () => boolean
  /** How many files this entry may still accept (Workshop passes its remaining slots). */
  maxFiles?: () => number
  maxBytes?: number
  acceptedTypes?: readonly string[]
  onFiles: (files: File[]) => void | Promise<void>
  onRejected?: (result: ImageDropCollection) => void
  onBusy?: () => void
  onError?: (error: unknown) => void
}

export interface UseImageFileDropReturn {
  dragging: Ref<boolean>
}

/**
 * Page-wide image drop wiring for non-canvas views.
 *
 * Listeners live on window so a file can be dropped anywhere on the current
 * page. `dragging` drives the shared overlay; no dragover render work happens
 * here beyond setting the copy cursor.
 */
export function useImageFileDrop(options: UseImageFileDropOptions): UseImageFileDropReturn {
  const dragging = ref(false)
  let dragDepth = 0
  let attached = false

  function canAccept(): boolean {
    try {
      return options.enabled ? options.enabled() : true
    } catch {
      return false
    }
  }

  function resetDrag(): void {
    dragDepth = 0
    dragging.value = false
  }

  function reportError(error: unknown): void {
    try {
      options.onError?.(error)
    } catch {
      /* the drop path must never surface as an uncaught event handler error */
    }
  }

  function onDragEnter(event: DragEvent): void {
    if (!isImageDragEvent(event)) return
    event.preventDefault()
    dragDepth += 1
    dragging.value = canAccept()
  }

  function onDragOver(event: DragEvent): void {
    if (!isImageDragEvent(event)) return
    event.preventDefault()
    const active = canAccept()
    try {
      if (event.dataTransfer) event.dataTransfer.dropEffect = active ? 'copy' : 'none'
    } catch {
      /* some synthetic drags expose a read-only transfer */
    }
    // A busy view must not keep highlighting if generation started mid-drag.
    dragging.value = active
  }

  function onDragLeave(event: DragEvent): void {
    if (dragDepth <= 0) return
    dragDepth = Math.max(0, dragDepth - 1)
    const leftWindow = event.relatedTarget === null
      || event.clientX <= 0
      || event.clientY <= 0
      || event.clientX >= window.innerWidth
      || event.clientY >= window.innerHeight
    if (dragDepth === 0 || leftWindow) resetDrag()
  }

  async function onDrop(event: DragEvent): Promise<void> {
    if (!isImageDragEvent(event)) return
    // File drops must never navigate the tab to the dropped image.
    event.preventDefault()
    const transfer = event.dataTransfer
    resetDrag()
    try {
      if (!canAccept()) {
        try {
          options.onBusy?.()
        } catch (error) {
          reportError(error)
        }
        return
      }
      const directories = directoryNamesFromTransfer(transfer)
      const limit = Math.max(0, Math.floor(options.maxFiles ? options.maxFiles() : 1))
      const result = collectImageFiles(transfer?.files ?? [], {
        maxFiles: limit,
        maxBytes: options.maxBytes,
        acceptedTypes: options.acceptedTypes,
        directories,
      })
      for (const name of directories) {
        if (!result.rejected.some((item) => item.name === name)) {
          result.rejected.push({ name, reason: 'directory', message: `${name} 是文件夹，已忽略` })
        }
      }
      if (result.accepted.length) {
        try {
          await options.onFiles(result.accepted)
        } catch (error) {
          reportError(error)
        }
      }
      // Reported after the accepted files settle so a view's own success path
      // cannot clear the rejection notice.
      if (result.rejected.length || result.overflow > 0) {
        try {
          options.onRejected?.(result)
        } catch (error) {
          reportError(error)
        }
      }
    } catch (error) {
      reportError(error)
    }
  }

  function onBlur(): void {
    resetDrag()
  }

  function onDragEnd(): void {
    resetDrag()
  }

  function attach(): void {
    if (attached) return
    attached = true
    window.addEventListener('dragenter', onDragEnter)
    window.addEventListener('dragover', onDragOver)
    window.addEventListener('dragleave', onDragLeave)
    window.addEventListener('drop', onDrop)
    window.addEventListener('blur', onBlur)
    window.addEventListener('dragend', onDragEnd)
  }

  function detach(): void {
    if (!attached) return
    attached = false
    window.removeEventListener('dragenter', onDragEnter)
    window.removeEventListener('dragover', onDragOver)
    window.removeEventListener('dragleave', onDragLeave)
    window.removeEventListener('drop', onDrop)
    window.removeEventListener('blur', onBlur)
    window.removeEventListener('dragend', onDragEnd)
    resetDrag()
  }

  onMounted(attach)
  onBeforeUnmount(detach)
  watch(canAccept, (active) => {
    if (!active) resetDrag()
  })

  return { dragging }
}
