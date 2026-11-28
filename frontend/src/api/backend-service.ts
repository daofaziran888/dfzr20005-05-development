import { fetchJson, request } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  CandidateResult,
  DispatchResult,
  EntryRow,
  LoadingManifest,
  ManifestListResult,
  ManifestSubmitResult,
  OverviewResult,
  PageResult,
  TransportVehicle,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export async function transferColony(
  id: number,
  targetApiary: number | string,
  remark = '',
): Promise<ActionResult & { entry?: EntryRow | null }> {
  const response = await request(`/api/colony/${id}/transfer`, {
    method: 'POST',
    body: JSON.stringify({ values: { 目标蜂场: targetApiary, 备注说明: remark } }),
  })
  return await response.json()
}

export async function listVehicles(): Promise<TransportVehicle[]> {
  const payload = await fetchJson<{ items: TransportVehicle[] }>('/api/loading-manifests/vehicles')
  return payload.items
}

export async function listCandidates(params: {
  出发蜂场: number | string
  目的蜂场?: number | string
  时段开始?: string
  时段结束?: string
  车辆ID?: number | string
}): Promise<CandidateResult> {
  const query = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value) !== '') {
      query.set(key, String(value))
    }
  })
  return await fetchJson<CandidateResult>(`/api/loading-manifests/candidates?${query.toString()}`)
}

export async function submitManifest(
  values: Record<string, unknown>,
): Promise<ManifestSubmitResult> {
  const response = await request('/api/loading-manifests', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function listManifests(): Promise<ManifestListResult> {
  return await fetchJson<ManifestListResult>('/api/loading-manifests')
}

export async function getManifest(id: number): Promise<LoadingManifest> {
  return await fetchJson<LoadingManifest>(`/api/loading-manifests/${id}`)
}

export async function dispatchManifest(
  id: number,
  values: Record<string, unknown> = {},
): Promise<DispatchResult> {
  const response = await request(`/api/loading-manifests/${id}/dispatch`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function cancelManifest(id: number): Promise<ManifestSubmitResult> {
  const response = await request(`/api/loading-manifests/${id}/cancel`, { method: 'POST' })
  return await response.json()
}
