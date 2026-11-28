/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type TransportVehicle = {
  id: number
  车牌号: string
  车辆名称: string
  核定载箱数: number
  状态: string
  负责人?: string
  备注说明?: string
}

export type PendingColony = {
  id: number
  登记编号: string
  蜂种品系: string
  群势框数: string
  蜂王年龄: string
  关联蜂场: number
  status: string
  可排车: boolean
  状态说明: string
  占用清单: number | null
  占用车牌: string
}

export type CandidateResult = {
  出发蜂场: number
  目的蜂场: number | null
  剩余容量: number | null
  items: PendingColony[]
  total: number
}

export type ManifestLine = {
  id: number
  蜂群ID: number
  登记编号: string
  蜂种品系: string
  结果: string
  原因: string
  箱位序号: number | null
}

export type LoadingManifest = {
  id: number
  登记编号: string
  请求编号: string
  车辆ID: number
  车牌号: string
  车辆名称: string
  出发蜂场: number
  目的蜂场: number
  目标蜜源: string
  时段开始: string
  时段结束: string
  班次: string
  状态: string
  关联转场计划: number | null
  发车时间: string | null
  申请蜂群: number[]
  箱数: number
  剩余容量: number
  已装车蜂群: number[]
  未装成蜂群: number[]
  剩余待排蜂群: number[]
  装载行: ManifestLine[]
  负责人?: string
  备注说明?: string
}

export type ManifestSubmitResult = ActionResult & {
  replayed?: boolean
  manifest?: LoadingManifest
  accepted_colony_ids?: number[]
  remaining_colony_ids?: number[]
  remaining_capacity?: number
  accepted?: ManifestLine[]
  rejected?: ManifestLine[]
}

export type ManifestListResult = {
  items: LoadingManifest[]
  total: number
}

export type DispatchResult = ActionResult & {
  entry?: {
    manifest?: LoadingManifest
    migration?: EntryRow
  }
}

