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

export async function fetchApiReference(): Promise<ApiDocReference> {
  const response = await apiClient.get<never, ApiDocReference>('/api/api-docs')
  return response
}
