import { useEffect } from 'react'
import { api } from '../api/client'
import { useJobStore } from '../store/jobStore'
import type { PqrReport, Quote, SkuMatch } from '../api/types'

export function useJobStream() {
  const { jobId, streamKey, setJobState } = useJobStore()

  useEffect(() => {
    if (!jobId) return
    const es = new EventSource(api.streamUrl(jobId))

    es.addEventListener('node_start', (e) => {
      const data = JSON.parse(e.data)
      setJobState({ currentNode: data.node, status: 'running' })
    })

    es.addEventListener('node_complete', (e) => {
      const data = JSON.parse(e.data)
      const update: Parameters<typeof setJobState>[0] = {
        progressPct: data.progress_pct,
      }
      if (data.payload?.pqr_report) {
        update.pqrReport = data.payload.pqr_report as PqrReport
      }
      if (data.payload?.selected_sku) {
        update.selectedSku = data.payload.selected_sku as SkuMatch[]
      }
      if (data.payload?.final_quote) {
        update.finalQuote = data.payload.final_quote as Quote
      }
      setJobState(update)
    })

    es.addEventListener('interrupted', (e) => {
      const data = JSON.parse(e.data)
      setJobState({
        status: 'interrupted',
        lowConfidenceItems: data.low_confidence_items ?? [],
      })
    })

    es.addEventListener('complete', (e) => {
      const data = JSON.parse(e.data)
      setJobState({ status: 'complete', draftResponse: data.draft_response ?? '', progressPct: 100 })
      es.close()
    })

    es.addEventListener('error', (e: MessageEvent) => {
      try {
        const data = JSON.parse(e.data)
        setJobState({ status: 'failed', error: data.message })
      } catch {
        setJobState({ status: 'failed', error: 'Stream connection lost' })
      }
      es.close()
    })

    es.onerror = () => {
      es.close()
    }

    return () => es.close()
  }, [jobId, streamKey, setJobState])
}
