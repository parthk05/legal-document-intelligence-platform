import type { components } from './schema'

// Where the API lives. Override with VITE_API_URL in frontend/.env.local.
export const API_URL = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8010'

export type HealthReport = components['schemas']['HealthReport']

// /health answers 503 with a full report when a dependency is down; that is data, not an error.
export async function fetchHealth(): Promise<HealthReport> {
  const response = await fetch(`${API_URL}/health`)
  if (response.status !== 200 && response.status !== 503) {
    throw new Error(`Unexpected response ${response.status}`)
  }
  return (await response.json()) as HealthReport
}
