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
  user_id: number;
  requested: string;
  available_before: number;
  taken: number;
  remaining_after: number;
}

export interface RecipientBreakdown {
  rep: string;
  user_id: number;
  weight: number;
  available_before: number;
  assigned: number;
  total_after: number;
}

export interface ReassignmentPlan {
  total_leads_distributed: number;
  use_custom_weights: boolean;
  sources: SourceBreakdown[];
  recipients: RecipientBreakdown[];
}

export interface ExportCsvResponse {
  exported: boolean;
  filename: string;
  path: string;
}

export interface ApplyReassignmentResponse {
  applied: boolean;
}
