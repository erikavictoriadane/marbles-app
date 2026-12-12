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

export interface ApplyReassignmentResponse {
  applied: boolean;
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
