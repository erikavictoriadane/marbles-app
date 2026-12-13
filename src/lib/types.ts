export interface SourceRow {
  id: number;
  numLeads: string;
  rep: string;
}

export interface RecipientRow {
  id: number;
  rep: string;
  weight: string;
}

export interface SourceBreakdown {
  rep: string;
  user_id: string;
  requested: string;
  available_accounts: number;
  available_contacts: number;
  accounts_taken: number;
  contacts_taken: number;
  available_before: number;
  taken: number;
  remaining_after: number;
}

export interface RecipientBreakdown {
  rep: string;
  user_id: string;
  weight: number;
  accounts_assigned: number;
  contacts_assigned: number;
  assigned: number;
}

export interface ReassignmentPlan {
  total_accounts_distributed: number;
  total_contacts_distributed: number;
  total_leads_distributed: number;
  use_custom_weights: boolean;
  sources: SourceBreakdown[];
  recipients: RecipientBreakdown[];
}

export interface ExportCsvResponse {
  exported: boolean;
  filename: string;
  path: string;
  rows?: number;
}

export interface ApplyErrorSummary {
  error_type: string;
  count: number;
}

export interface ErrorLogFile {
  filename: string;
  path: string;
}

export interface ApplyReassignmentResponse {
  applied: boolean;
  accounts_attempted: number;
  accounts_succeeded: number;
  accounts_failed: number;
  contacts_attempted: number;
  contacts_succeeded: number;
  contacts_failed: number;
  total_errors: number;
  unique_errors: ApplyErrorSummary[];
  error_log: ErrorLogFile | null;
  error_log_error: string | null;
  csv_export: ExportCsvResponse | null;
  csv_export_error: string | null;
}

export interface SubmitProgressResponse {
  active: boolean;
  stage: "idle" | "querying" | "filtering" | "distributing" | "complete" | "error";
  percent: number;
  message: string;
  completed_queries: number;
  total_queries: number;
  contacts_fetched: number;
  contacts_total: number;
}
