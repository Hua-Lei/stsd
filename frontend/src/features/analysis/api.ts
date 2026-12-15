import { request, type RequestOptions } from '../../api/http'
import type {
  AnalysisAssistView,
  AnalysisContent,
  AnalysisSummary,
  AnalysisView,
  CreateAnalysisPayload,
  DefectReportView,
  ExportResultView,
  RunReportStatusView,
  RunReportView,
} from './types'

function analysesPath(projectId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/analyses`
}

function analysisPath(projectId: string, analysisId: string): string {
  return `${analysesPath(projectId)}/${encodeURIComponent(analysisId)}`
}

function runReportPath(projectId: string, runId: string): string {
  return `/projects/${encodeURIComponent(projectId)}/runs/${encodeURIComponent(runId)}/analysis-report`
}

export function listAnalyses(
  projectId: string,
  query: { run_id?: string; task_id?: string; category?: string; status?: string; limit?: number } = {},
  options: RequestOptions = {},
): Promise<AnalysisSummary[]> {
  const search = new URLSearchParams()
  if (query.run_id) search.set('run_id', query.run_id)
  if (query.task_id) search.set('task_id', query.task_id)
  if (query.category) search.set('category', query.category)
  if (query.status) search.set('status', query.status)
  if (query.limit) search.set('limit', String(query.limit))
  const suffix = search.toString() ? `?${search.toString()}` : ''
  return request<AnalysisSummary[]>(`${analysesPath(projectId)}${suffix}`, {
    ...options,
    method: 'GET',
  })
}

export function assistAnalysis(
  projectId: string,
  payload: { run_id: string; testpoint_id: string; revision_ver: number },
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisAssistView> {
  return request<AnalysisAssistView>(`${analysesPath(projectId)}/assist`, {
    ...options,
    method: 'POST',
    actorId,
    body: payload,
  })
}

export function exportAnalysis(
  projectId: string,
  analysisId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<ExportResultView> {
  return request<ExportResultView>(
    `${analysisPath(projectId, analysisId)}/export`,
    {
      ...options,
      method: 'POST',
      actorId,
    },
  )
}

export function getAnalysis(
  projectId: string,
  analysisId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(analysisPath(projectId, analysisId), {
    ...options,
    method: 'GET',
  })
}

export function createAnalysis(
  projectId: string,
  payload: CreateAnalysisPayload,
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(analysesPath(projectId), {
    ...options,
    method: 'POST',
    actorId,
    body: payload,
  })
}

export function updateAnalysis(
  projectId: string,
  analysisId: string,
  payload: AnalysisContent,
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(analysisPath(projectId, analysisId), {
    ...options,
    method: 'PUT',
    actorId,
    body: payload,
  })
}

export function confirmAnalysis(
  projectId: string,
  analysisId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(`${analysisPath(projectId, analysisId)}/confirm`, {
    ...options,
    method: 'POST',
    actorId,
  })
}

export function reopenAnalysis(
  projectId: string,
  analysisId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(`${analysisPath(projectId, analysisId)}/reopen`, {
    ...options,
    method: 'POST',
    actorId,
  })
}

export function addAnalysisVerification(
  projectId: string,
  analysisId: string,
  payload: { run_id: string; note?: string },
  actorId: string,
  options: RequestOptions = {},
): Promise<AnalysisView> {
  return request<AnalysisView>(
    `${analysisPath(projectId, analysisId)}/verifications`,
    {
      ...options,
      method: 'POST',
      actorId,
      body: { run_id: payload.run_id, note: payload.note ?? '' },
    },
  )
}

export function getDefectReport(
  projectId: string,
  analysisId: string,
  options: RequestOptions = {},
): Promise<DefectReportView> {
  return request<DefectReportView>(`${analysisPath(projectId, analysisId)}/report`, {
    ...options,
    method: 'GET',
  })
}

export function getRunReportStatus(
  projectId: string,
  runId: string,
  options: RequestOptions = {},
): Promise<RunReportStatusView> {
  return request<RunReportStatusView>(`${runReportPath(projectId, runId)}/status`, {
    ...options,
    method: 'GET',
  })
}

export function getRunReport(
  projectId: string,
  runId: string,
  options: RequestOptions = {},
): Promise<RunReportView> {
  return request<RunReportView>(runReportPath(projectId, runId), {
    ...options,
    method: 'GET',
  })
}

export function generateRunReport(
  projectId: string,
  runId: string,
  actorId: string,
  options: RequestOptions = {},
): Promise<RunReportView> {
  return request<RunReportView>(runReportPath(projectId, runId), {
    ...options,
    method: 'POST',
    actorId,
  })
}
