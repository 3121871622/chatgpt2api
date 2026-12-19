import apiClient from './client'

export type ApiDocAuth = {
  type: 'api_key' | 'admin' | 'identity' | 'public' | 'optional' | 'conditional'
  label: string
  header: string
  description: string
}

export type ApiDocParameter = {
  name: string
  in: 'path' | 'query' | 'header' | 'cookie' | string
  required: boolean
  type: string
  description: string
  default?: unknown
  example?: unknown
  enum?: unknown[]
}

export type ApiDocField = {
  name: string
  type: string
  required: boolean
  description: string
  default?: unknown
  example?: unknown
  enum?: unknown[]
}

export type ApiDocRequestBody = {
  required: boolean
  content_types: string[]
  fields: ApiDocField[]
  fields_truncated: boolean
  example: unknown
  notes?: string[]
}

export type ApiDocResponse = {
  status: string
  description: string
  content_types: string[]
}

export type ApiDocEndpoint = {
  id: string
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  path: string
  group: string
  summary: string
  title: string
  description: string
  auth: ApiDocAuth
  content_types: string[]
  parameters: ApiDocParameter[]
  request_body: ApiDocRequestBody | null
  responses: ApiDocResponse[]
  notes: string[]
  curl: string
}

export type ApiDocGroup = {
  key: string
  label: string
  description: string
  count: number
}

export type ApiDocReference = {
  version: string
  generated_at: number
  total: number
  groups: ApiDocGroup[]
  methods: Record<string, number>
  content_types: Record<string, number>
  endpoints: ApiDocEndpoint[]
}

// The reference payload is ~257KB for ~175 endpoints. ApiDocs remounts on
// every visit (it is not KeepAlive-cached), so keep one short-lived copy in
// module scope and share concurrent mounts. "刷新文档" passes force=true.
const API_DOCS_CACHE_TTL_MS = 120_000
let cachedReference: ApiDocReference | null = null
let cachedAt = 0
let inflightReference: Promise<ApiDocReference> | null = null

export async function fetchApiReference(options: { force?: boolean } = {}): Promise<ApiDocReference> {
  const force = options.force === true
  if (!force && cachedReference && Date.now() - cachedAt < API_DOCS_CACHE_TTL_MS) {
    return cachedReference
  }
  if (!force && inflightReference) return inflightReference
  const request = apiClient.get<never, ApiDocReference>('/api/api-docs').then((response) => {
    cachedReference = response
    cachedAt = Date.now()
    return response
  })
  inflightReference = request
  try {
    return await request
  } finally {
    if (inflightReference === request) inflightReference = null
  }
}
