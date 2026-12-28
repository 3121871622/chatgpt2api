/** Canvas document model aligned with basketikun/infinite-canvas (MIT, d9394509). */
export type CanvasNodeType = 'text' | 'image' | 'video' | 'audio' | 'group'
export type CanvasBackgroundMode = 'dots' | 'lines' | 'blank'

export interface CanvasImageResult {
  id: string
  url: string
  status?: string
  naturalWidth?: number
  naturalHeight?: number
}

export interface CanvasReference {
  kind: 'image' | 'video' | 'audio'
  url: string
}

export interface CanvasNodeMetadata {
  content?: string
  prompt?: string
  status?: 'idle' | 'success' | 'loading' | 'error'
  errorDetails?: string
  model?: string
  size?: string
  quality?: string
  count?: number
  images?: CanvasImageResult[]
  primaryImageId?: string
  references?: CanvasReference[]
  /** Extra reference images uploaded from the generator panel (max total refs=10). */
  referenceUrls?: string[]
  generationType?: 'generation' | 'edit'
  imageEditMode?: 'mask' | 'angle' | 'source'
  groupId?: string
  fontSize?: number
  legacyRoundId?: string
  [key: string]: unknown
}

export interface CanvasNodeData {
  id: string
  type: CanvasNodeType | (string & {})
  title: string
  position: { x: number; y: number }
  width: number
  height: number
  metadata: CanvasNodeMetadata
}

export interface CanvasConnection {
  id: string
  fromNodeId: string
  toNodeId: string
}

export interface CanvasViewport {
  x: number
  y: number
  k: number
}

export interface CanvasDocument {
  schemaVersion: 1
  id: string
  title: string
  createdAt: string
  updatedAt: string
  backgroundMode: CanvasBackgroundMode
  showImageInfo: boolean
  viewport: CanvasViewport
  nodes: CanvasNodeData[]
  connections: CanvasConnection[]
}

export interface CanvasDocumentsState {
  version: 1
  projects: CanvasDocument[]
}
