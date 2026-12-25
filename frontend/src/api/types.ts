// Types mirroring the FastAPI Pydantic v2 Enterprise models

export type AcquisitionMode = 'simulation' | 'web_scrape' | 'pdf' | 'autonomous' | 'inbox'
export type JobStatus = 'pending' | 'running' | 'interrupted' | 'complete' | 'failed'
export type UserRole = 'admin' | 'sales' | 'engineer' | 'commercial'

export interface UserPermissions {
  can_discover: boolean
  can_approve_hitl: boolean
  can_reprice: boolean
  can_manage_vault: boolean
  can_trigger_scheduler: boolean
  can_view_audit: boolean
}

export interface AuthUser {
  user_id: string
  email: string
  full_name: string
  role: UserRole
  permissions: UserPermissions
}

export interface ComplianceRow {
  parameter: string
  required: string
  offered: string
  status: 'COMPLIANT' | 'SUPERIOR' | 'MINOR_DEVIATION' | 'UNVERIFIED_IN_DATASHEET' | 'HARD_DEVIATION' | string
  evidence?: string | null
}

export interface AlternativeSku {
  sku_id: string
  description: string
  unit_price: number
  confidence: number
}

export interface SkuMatch {
  line_no?: string
  rfp_item_name: string
  selected_sku: string
  matched_description?: string
  quantity: number | null
  confidence: number
  disposition?: string
  citation?: string
  reason: string
  unverified_clauses?: string[]
  critic_verdict?: 'APPROVED' | 'FLAGGED_RISK' | 'DETERMINISTIC_ONLY' | string
  critic_finding?: string | null
  compliance_matrix?: ComplianceRow[]
  alternatives?: AlternativeSku[]
}

export interface LineItem {
  line_no?: string
  rfp_item_name?: string
  sku_id?: string
  description: string
  hsn_code?: string
  unit_price: number
  margin_pct?: number
  discount_pct?: number
  quoted_unit_price?: number
  quantity: number
  drums?: number
  subtotal: number
  quoted_subtotal?: number
  is_rate_contract?: boolean
}

export interface MatchedService {
  service_id: string
  description: string
  category: string
  quantity: number
  unit_cost: number
  total_cost: number
}

export interface CommercialParams {
  default_margin_pct: number
  copper_inr_per_kg: number
  aluminium_inr_per_kg: number
  freight_distance_km: number
  freight_rate_per_drum_km: number
  transit_insurance_pct: number
  payment_credit_days: number
  annual_interest_rate_pct: number
  emd_amount_inr: number
  pbg_pct: number
  per_line_overrides: Record<string, {
    margin_pct?: number
    discount_pct?: number
    quantity?: number
    unit_price?: number
  }>
}

export interface Quote {
  line_items: LineItem[]
  material_subtotal?: number
  material_quoted_subtotal?: number
  service_fees: number
  matched_services?: MatchedService[]
  total_drums?: number
  base_total: number
  freight_cost?: number
  finance_cost?: number
  finance_breakdown?: {
    credit_days_cost: number
    emd_lockup_cost: number
    pbg_bg_commission: number
  }
  margin_pct?: number
  margin_amount: number
  final_total_price: number
  gst_rate_pct?: number
  gst_amount?: number
  grand_total_incl_gst?: number
  metal_index_basis?: {
    copper_inr_per_kg: number
    aluminium_inr_per_kg: number
  }
  commercial_params?: CommercialParams
}

export interface PqrCheck {
  criterion: string
  required: string
  company_status: string
  status: 'PASS' | 'WARN' | 'FAIL' | string
  detail: string
}

export interface CertificateRecord {
  cert_id: string
  cert_type: string
  standard_code: string
  title: string
  issuing_body: string
  certificate_no: string
  valid_from?: string
  valid_until: string
  max_voltage_kv: number
  file_path?: string
  status?: string
  computed_status?: 'ACTIVE' | 'EXPIRING_SOON' | 'EXPIRED' | string
  days_remaining?: number | null
}

export interface PqrReport {
  decision: 'GO' | 'CONDITIONAL_GO' | 'NO_GO' | string
  score: number
  recommendation: string
  company_name: string
  max_voltage_required_kv: number
  checks: PqrCheck[]
  matched_certificates: CertificateRecord[]
}

export interface CompanyProfile {
  id: number
  company_name: string
  max_voltage_kv: number
  annual_turnover_cr: number
  years_experience: number
  past_supply_km: number
  rdso_approved: boolean
  iso_certified: boolean
  plant_location: string
  default_margin_pct: number
  updated_at?: string
}

export interface CatalogSku {
  sku_id: string
  description: string
  unit_price: number
  product_family: string
  voltage_kv: number
  conductor_material: string
  cores: number
  cross_section_sqmm: number
  insulation: string
  armour_type: string
  standard_code: string
}

export interface TenderInboxItem {
  tender_id: string
  ref_no: string
  title: string
  authority: string
  portal: string
  url: string
  local_file_path: string
  deadline: string
  relevance_score: number
  pqr_summary: string
  corrigendum_note: string
  source_type?: string
  lifecycle_status?: 'ACTIVE' | 'EXPIRED_ARCHIVED' | string
}

export interface BoqVerification {
  verdict: 'VERIFIED' | 'WARNINGS_DETECTED' | 'HALLUCINATION_OR_GAP_RISK' | string
  sequence_status: 'CONTINUOUS' | 'GAP_DETECTED' | 'UNNUMBERED' | string
  missing_line_numbers: number[]
  checksum_status: 'CHECKSUM_MATCH' | 'CHECKSUM_MISMATCH' | 'NO_TOTAL_ROW_IN_DOC' | string
  stated_total_m: number | null
  extracted_total_m: number
  ungrounded_items_count: number
  dual_pass_verified_count: number
  boq_rows_kept: number
  excluded_rows_count: number
  pages_total: number
  pages_read: number
  unreadable_scanned_pages: number
  tables_parsed: number
  warnings: string[]
}

export interface ExcludedBoqRow {
  line_no: string
  description: string
  reason: string
  citation: string
}

export interface GoldenBenchmarkCase {
  case_id: string
  category: string
  description: string
  expected: string
  actual: string
  passed: boolean
}

export interface GoldenBenchmarkResponse {
  summary: {
    total_cases: number
    passed_cases: number
    overall_pass_rate_pct: number
    syntactic_top1_accuracy_pct: number
    unsafe_escape_rate_pct: number
    semantic_trap_catch_rate_pct: number
    completeness_catch_rate_pct: number
    duration_ms: number
  }
  cases: GoldenBenchmarkCase[]
  production_feedback_cases: Array<{
    timestamp: string
    engineer: string
    job_id: string
    sku_overrides: Record<string, string>
  }>
}

export interface RejectedTenderItem {
  reject_id: string
  portal: string
  title: string
  url: string
  rejection_reason: string
  relevance_score: number
  rejected_at: string
}

export interface JobHistoryItem {
  job_id: string
  status: JobStatus
  mode: string
  title: string
  authority: string
  progress_pct: number
  pqr_decision?: string | null
  final_total_price?: number
  created_by?: string
  created_at: string
}

export interface JobStatusResponse {
  job_id: string
  status: JobStatus
  progress_pct: number
  current_node: string | null
  selected_sku: SkuMatch[] | null
  final_quote: Quote | null
  pqr_report?: PqrReport | null
  draft_response: string | null
  error: string | null
  created_at: string
  completed_at: string | null
}

export interface DiscoverRequest {
  mode: AcquisitionMode
  url?: string
  file_id?: string
  portals?: string[]
  tender_id?: string
}

export interface TenderCandidate {
  tender_id?: string | null
  ref_no?: string | null
  title: string
  authority?: string | null
  url: string
  local_file_path?: string | null
  deadline?: string | null
  portal: string | null
  score: number
  is_best: boolean
  description: string | null
  corrigendum_note?: string | null
}

export interface DiscoverResponse {
  rfp_data: Record<string, unknown>
  candidates: TenderCandidate[]
  pqr_report?: PqrReport | null
  error?: string
}

export interface CreateJobRequest {
  rfp_data: Record<string, unknown>
  mode: AcquisitionMode
  technical_feedback?: string
}

export interface ResumeRequest {
  technical_feedback: string
  sku_overrides?: Record<string, string>
  force_approve?: boolean
}

export interface SchedulerRun {
  run_id: string
  trigger_type: string
  portals: string[]
  tenders_found: number
  corrigenda_detected: number
  status: string
  error?: string
  started_at: string
  finished_at?: string
}

export interface SchedulerStatus {
  enabled: boolean
  interval_minutes: number
  portals: string[]
  is_running_cycle: boolean
  last_run_at: string | null
  next_run_at: string | null
  imap_configured: boolean
  recent_runs: SchedulerRun[]
}

export interface AuditLogEntry {
  log_id: string
  timestamp: string
  user_email: string
  user_role: string
  action: string
  resource_type: string
  resource_id: string
  details: Record<string, unknown>
}

export interface PreBidQuery {
  query_no: number
  clause_ref: string
  category: string
  tender_issue: string
  bidder_query: string
  requested_clarification: string
  priority: 'CRITICAL' | 'HIGH' | 'MEDIUM' | 'LOW' | string
}

export interface MtoEstimateResponse {
  parsed_design: {
    voltage_kv: number
    cores: number
    cross_section_sqmm: number
    conductor_material: string
    insulation: string
    armour_type: string
    insulation_thickness_mm: number
    approx_overall_diameter_mm: number
    special_features: string[]
  }
  bom_weights_kg_per_km: {
    conductor_metal: number
    insulation_compound: number
    metallic_screen: number
    armour: number
    inner_and_outer_sheath: number
    total_cable_weight_kg_km: number
  }
  cost_breakdown_inr_per_m: {
    conductor_metal: number
    insulation_compound: number
    metallic_screen: number
    armour: number
    sheath_and_bedding: number
    special_features_adder: number
    manufacturing_conversion: number
    ex_works_unit_cost: number
    quoted_unit_price: number
  }
  order_summary: {
    length_m: number
    margin_pct: number
    drum_length_m: number
    estimated_drums: number
    total_weight_mt: number
    total_ex_works_inr: number
    total_quoted_ex_gst_inr: number
    total_quoted_incl_gst_inr: number
  }
}

export interface ReverseAuctionResponse {
  current_bid_ex_gst: number
  current_bid_incl_gst: number
  hard_cost_ex_gst: number
  hard_cost_incl_gst: number
  min_margin_pct: number
  walk_away_floor_ex_gst: number
  walk_away_floor_incl_gst: number
  ra_headroom_incl_gst: number
  ra_headroom_pct: number
  l1_analysis: {
    competitor_l1_incl_gst: number
    proposed_bid_incl_gst: number
    proposed_bid_ex_gst: number
    net_profit_inr: number
    net_margin_pct: number
    verdict: 'SAFE_TO_BID' | 'THIN_MARGIN_WARN' | 'WALK_AWAY_LOSS' | string
    recommendation: string
  } | null
  decrement_ladder: Array<{
    round: number
    bid_incl_gst: number
    bid_ex_gst: number
    net_margin_pct: number
    net_profit_inr: number
    status: string
  }>
}

export interface SystemStatus {
  db_backend: string
  event_bus: string
  scheduler: {
    enabled: boolean
    interval_minutes: number
    last_run_at: string | null
    next_run_at: string | null
    imap_configured: boolean
  }
  counts: {
    skus: number
    tenders: number
    jobs: number
    certificates: number
    expiring_certificates: number
  }
  current_user: AuthUser
}
