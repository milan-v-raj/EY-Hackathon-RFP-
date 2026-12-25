import { create } from 'zustand'
import type { JobStatus, PqrReport, Quote, SkuMatch, TenderCandidate } from '../api/types'

interface JobState {
  jobId: string | null
  streamKey: number
  status: JobStatus | 'idle'
  progressPct: number
  currentNode: string | null
  rfpData: Record<string, unknown> | null
  pqrReport: PqrReport | null
  candidates: TenderCandidate[]
  selectedSku: SkuMatch[]
  finalQuote: Quote | null
  draftResponse: string
  lowConfidenceItems: SkuMatch[]
  error: string | null

  setJobId: (id: string) => void
  setJobState: (partial: Partial<Omit<JobState, 'setJobId' | 'setJobState' | 'reset' | 'triggerReconnect'>>) => void
  triggerReconnect: () => void
  reset: () => void
}

const initial = {
  jobId: null,
  streamKey: 0,
  status: 'idle' as const,
  progressPct: 0,
  currentNode: null,
  rfpData: null,
  pqrReport: null,
  candidates: [] as TenderCandidate[],
  selectedSku: [] as SkuMatch[],
  finalQuote: null,
  draftResponse: '',
  lowConfidenceItems: [] as SkuMatch[],
  error: null,
}

export const useJobStore = create<JobState>((set) => ({
  ...initial,
  setJobId: (id) => set({ jobId: id }),
  setJobState: (partial) => set(partial),
  triggerReconnect: () => set((s) => ({ streamKey: s.streamKey + 1 })),
  reset: () => set((s) => ({ ...initial, rfpData: s.rfpData, pqrReport: s.pqrReport, candidates: s.candidates })),
}))
