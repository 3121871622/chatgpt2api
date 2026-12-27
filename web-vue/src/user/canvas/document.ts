import type {
  CanvasBackgroundMode,
  CanvasConnection,
  CanvasDocument,
  CanvasDocumentsState,
  CanvasNodeData,
  CanvasNodeMetadata,
  CanvasNodeType,
  CanvasViewport,
} from './types'
import { MAX_SCALE, MIN_SCALE, clampScale } from './viewport'

export interface CanvasNodeSpec {
  title: string
  width: number
  height: number
}

export const CANVAS_NODE_SPECS: Record<'text' | 'image' | 'video' | 'audio' | 'group', CanvasNodeSpec> = {
  text: { title: '文本节点', width: 340, height: 240 },
  image: { title: '图片节点', width: 340, height: 240 },
  video: { title: '视频节点', width: 420, height: 236 },
  audio: { title: '音频节点', width: 340, height: 120 },
  group: { title: '分组', width: 760, height: 480 },
}

export function nodeSpec(type: CanvasNodeType | string): CanvasNodeSpec {
  return CANVAS_NODE_SPECS[(type as keyof typeof CANVAS_NODE_SPECS)] || CANVAS_NODE_SPECS.image
}

export function makeCanvasId(prefix = 'canvas'): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return `${prefix}-${crypto.randomUUID()}`
  } catch {
    /* fall through to timestamp ids */
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

function asRecord(raw: unknown): Record<string, unknown> {
  return raw !== null && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : {}
}

function asNumber(raw: unknown, fallback: number): number {
  const value = typeof raw === 'number' ? raw : Number(raw)
  return Number.isFinite(value) ? value : fallback
}

function isoDate(raw: unknown, fallback = Date.now()): string {
  if (typeof raw === 'string' && raw.trim()) {
    const parsed = Date.parse(raw)
    if (Number.isFinite(parsed)) return new Date(parsed).toISOString()
  }
  if (typeof raw === 'number' && Number.isFinite(raw)) {
    const value = raw < 1e12 ? raw * 1000 : raw
    return new Date(value).toISOString()
  }
  return new Date(fallback).toISOString()
}

function backgroundMode(raw: unknown): CanvasBackgroundMode {
  return raw === 'lines' || raw === 'grid' ? 'lines' : raw === 'blank' || raw === 'plain' ? 'blank' : 'dots'
}

function normalizeViewport(raw: unknown): CanvasViewport {
  const value = asRecord(raw)
  return {
    x: asNumber(value.x, 0),
    y: asNumber(value.y, 0),
    k: clampScale(asNumber(value.k, 1)),
  }
}

function normalizeMetadata(raw: unknown): CanvasNodeMetadata {
  const value = asRecord(raw)
  const metadata: CanvasNodeMetadata = { ...value }
  if (Array.isArray(value.images)) {
    metadata.images = value.images
      .map((entry) => asRecord(entry))
      .filter((entry) => typeof entry.url === 'string' && entry.url)
      .map((entry, index) => ({
        id: typeof entry.id === 'string' && entry.id ? entry.id : `image-${index + 1}`,
        url: String(entry.url),
        ...(typeof entry.status === 'string' ? { status: entry.status } : {}),
        ...(Number.isFinite(Number(entry.naturalWidth)) ? { naturalWidth: Number(entry.naturalWidth) } : {}),
        ...(Number.isFinite(Number(entry.naturalHeight)) ? { naturalHeight: Number(entry.naturalHeight) } : {}),
      }))
  }
  if (Array.isArray(value.references)) {
    metadata.references = value.references
      .map((entry) => asRecord(entry))
      .filter((entry) => (entry.kind === 'image' || entry.kind === 'video' || entry.kind === 'audio') && typeof entry.url === 'string')
      .map((entry) => ({ kind: entry.kind as 'image' | 'video' | 'audio', url: String(entry.url) }))
  }
  if (metadata.status !== 'idle' && metadata.status !== 'success' && metadata.status !== 'loading' && metadata.status !== 'error') {
    metadata.status = 'idle'
  }
  return metadata
}

export function normalizeCanvasNode(raw: unknown): CanvasNodeData | null {
  const value = asRecord(raw)
  const id = typeof value.id === 'string' ? value.id.trim() : ''
  if (!id) return null
  const type = typeof value.type === 'string' && value.type ? value.type : 'text'
  const spec = nodeSpec(type)
  const position = asRecord(value.position)
  const width = asNumber(value.width, spec.width)
  const height = asNumber(value.height, spec.height)
  if (width <= 0 || height <= 0) return null
  return {
    id,
    type,
    title: typeof value.title === 'string' && value.title.trim() ? value.title.trim() : spec.title,
    position: { x: asNumber(position.x, 0), y: asNumber(position.y, 0) },
    width,
    height,
    metadata: normalizeMetadata(value.metadata),
  }
}

function normalizeConnection(raw: unknown): CanvasConnection | null {
  const value = asRecord(raw)
  const fromNodeId = typeof value.fromNodeId === 'string' ? value.fromNodeId : ''
  const toNodeId = typeof value.toNodeId === 'string' ? value.toNodeId : ''
  if (!fromNodeId || !toNodeId || fromNodeId === toNodeId) return null
  return {
    id: typeof value.id === 'string' && value.id ? value.id : `legacy:${fromNodeId}->${toNodeId}`,
    fromNodeId,
    toNodeId,
  }
}

export function normalizeCanvasDocument(raw: unknown): CanvasDocument | null {
  const value = asRecord(raw)
  const id = typeof value.id === 'string' ? value.id.trim() : ''
  if (!id) return null
  const nodes = (Array.isArray(value.nodes) ? value.nodes : [])
    .map(normalizeCanvasNode)
    .filter((node): node is CanvasNodeData => !!node)
  const nodeIds = new Set(nodes.map((node) => node.id))
  const seen = new Set<string>()
  const connections = (Array.isArray(value.connections) ? value.connections : [])
    .map(normalizeConnection)
    .filter((edge): edge is CanvasConnection => {
      if (!edge || !nodeIds.has(edge.fromNodeId) || !nodeIds.has(edge.toNodeId) || seen.has(edge.id)) return false
      seen.add(edge.id)
      return true
    })
  const now = Date.now()
  return {
    schemaVersion: 1,
    id,
    title: typeof value.title === 'string' && value.title.trim() ? value.title.trim() : '未命名画布',
    createdAt: isoDate(value.createdAt, now),
    updatedAt: isoDate(value.updatedAt, now),
    backgroundMode: backgroundMode(value.backgroundMode),
    showImageInfo: value.showImageInfo === true,
    viewport: normalizeViewport(value.viewport),
    nodes,
    connections,
  }
}

export function normalizeCanvasDocumentsState(raw: unknown): CanvasDocumentsState {
  const value = asRecord(raw)
  const list = Array.isArray(value.projects) ? value.projects : Array.isArray(raw) ? raw : []
  const seen = new Set<string>()
  const projects = list
    .map(normalizeCanvasDocument)
    .filter((doc): doc is CanvasDocument => {
      if (!doc || seen.has(doc.id)) return false
      seen.add(doc.id)
      return true
    })
  return { version: 1, projects }
}

export function createCanvasDocument(title = '未命名画布'): CanvasDocument {
  const now = new Date().toISOString()
  return {
    schemaVersion: 1,
    id: makeCanvasId('doc'),
    title: title.trim() || '未命名画布',
    createdAt: now,
    updatedAt: now,
    backgroundMode: 'dots',
    showImageInfo: false,
    viewport: { x: 0, y: 0, k: 1 },
    nodes: [],
    connections: [],
  }
}

export function createCanvasNode(type: CanvasNodeType | string, x: number, y: number): CanvasNodeData {
  const spec = nodeSpec(type)
  const id = makeCanvasId('node')
  return {
    id,
    type,
    title: spec.title,
    position: { x, y },
    width: spec.width,
    height: spec.height,
    metadata: type === 'text'
      ? { content: '', fontSize: 16, status: 'idle' }
      : { status: 'idle' },
  }
}

export function cloneCanvasDocument(doc: CanvasDocument): CanvasDocument {
  return JSON.parse(JSON.stringify(doc)) as CanvasDocument
}

/**
 * One-time view of the previous single-canvas state. The old namespaces are
 * deliberately left untouched so the old page / rollback path keeps working.
 */
export function migrateLegacyCanvasData(input: unknown): CanvasDocument[] {
  const value = asRecord(input)
  const rawProjects = Array.isArray(value.projects) ? value.projects : []
  const globalRounds = Array.isArray(value.rounds) ? value.rounds : []
  const globalNotes = Array.isArray(value.notes) ? value.notes : []
  const globalBg = backgroundMode(value.background)
  const projects: CanvasDocument[] = []
  const seen = new Set<string>()

  const addProject = (raw: unknown): void => {
    const item = asRecord(raw)
    const rawRounds = Array.isArray(item.rounds) ? item.rounds : globalRounds
    const rawNotes = Array.isArray(item.notes) ? item.notes : globalNotes
    let id = typeof item.id === 'string' && item.id ? item.id : makeCanvasId('doc')
    if (seen.has(id)) id = `${id}-${seen.size + 1}`
    seen.add(id)
    const nodes: CanvasNodeData[] = []
    const nodeIds = new Set<string>()
    rawRounds.forEach((entry, index) => {
      const round = asRecord(entry)
      const roundId = typeof round.id === 'string' && round.id ? round.id : makeCanvasId('node')
      if (nodeIds.has(roundId)) return
      nodeIds.add(roundId)
      const rawImages = Array.isArray(round.images) ? round.images : []
      const images = rawImages
        .filter((url): url is string => typeof url === 'string' && !!url)
        .map((url, imageIndex) => ({ id: `${roundId}-${imageIndex}`, url }))
      const rawStatus = round.status
      const status: CanvasNodeMetadata['status'] = rawStatus === 'done' ? 'success' : rawStatus === 'error' ? 'error' : rawStatus === 'running' ? 'loading' : 'idle'
      const prompt = typeof round.prompt === 'string' ? round.prompt : ''
      nodes.push({
        id: roundId,
        type: 'image',
        title: `图片节点 ${index + 1}`,
        position: { x: asNumber(round.x, 30), y: asNumber(round.y, 30) },
        width: 354,
        height: 240,
        metadata: {
          prompt,
          model: typeof round.model === 'string' ? round.model : '',
          size: typeof round.size === 'string' ? round.size : '',
          quality: typeof round.quality === 'string' ? round.quality : '',
          count: asNumber(round.n, 1) || 1,
          status,
          errorDetails: typeof round.error === 'string' ? round.error : '',
          images,
          ...(images.length ? { primaryImageId: images[0].id } : {}),
          legacyRoundId: roundId,
          ...(typeof round.refUrl === 'string' && round.refUrl ? { references: [{ kind: 'image' as const, url: round.refUrl }] } : {}),
        },
      })
    })
    rawNotes.forEach((entry, index) => {
      const note = asRecord(entry)
      if (typeof note.text !== 'string') return
      const noteId = typeof note.id === 'string' && note.id ? note.id : `legacy-note-${index + 1}`
      if (nodeIds.has(noteId)) return
      nodeIds.add(noteId)
      nodes.push({
        id: noteId,
        type: 'text',
        title: '便签',
        position: { x: asNumber(note.x, 30), y: asNumber(note.y, 30) },
        width: 220,
        height: 120,
        metadata: { content: note.text, fontSize: 14, status: 'idle' },
      })
    })
    const connections: CanvasConnection[] = []
    const edgeIds = new Set<string>()
    rawRounds.forEach((entry) => {
      const round = asRecord(entry)
      const roundId = typeof round.id === 'string' ? round.id : ''
      const parentId = typeof round.parentId === 'string' ? round.parentId : ''
      if (!roundId || !parentId || !nodeIds.has(roundId) || !nodeIds.has(parentId) || parentId === roundId) return
      const edgeId = `legacy:${parentId}->${roundId}`
      if (edgeIds.has(edgeId)) return
      edgeIds.add(edgeId)
      connections.push({ id: edgeId, fromNodeId: parentId, toNodeId: roundId })
    })
    const updatedAt = isoDate(item.updatedAt, Date.now())
    projects.push({
      schemaVersion: 1,
      id,
      title: typeof item.name === 'string' && item.name.trim() ? item.name.trim() : `画布 ${projects.length + 1}`,
      createdAt: updatedAt,
      updatedAt,
      backgroundMode: item.background === undefined ? globalBg : backgroundMode(item.background),
      showImageInfo: false,
      viewport: { x: 0, y: 0, k: 1 },
      nodes,
      connections,
    })
  }

  if (rawProjects.length) rawProjects.forEach(addProject)
  else if (globalRounds.length || globalNotes.length) addProject({ id: 'legacy-canvas', name: '我的画布', rounds: globalRounds, notes: globalNotes, background: globalBg })
  return projects
}

export function canvasViewportBounds(nodes: CanvasNodeData[], padding = 80): { x: number; y: number; width: number; height: number } {
  if (!nodes.length) return { x: 0, y: 0, width: 0, height: 0 }
  const minX = Math.min(...nodes.map((node) => node.position.x))
  const minY = Math.min(...nodes.map((node) => node.position.y))
  const maxX = Math.max(...nodes.map((node) => node.position.x + node.width))
  const maxY = Math.max(...nodes.map((node) => node.position.y + node.height))
  return { x: minX - padding, y: minY - padding, width: maxX - minX + padding * 2, height: maxY - minY + padding * 2 }
}

export const CANVAS_MIN_SCALE = MIN_SCALE
export const CANVAS_MAX_SCALE = MAX_SCALE
