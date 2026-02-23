export type Tenant = { id: number; name: string };
export type Project = { id: number; tenant_id: number; name: string };

export type Citation = {
  source_name: string;
  source_type: "document" | "video" | "email";
  snippet: string;
  source_url?: string | null;
  page?: number | null;
  start_time?: number | null;
  end_time?: number | null;
};

export type StreamEvent =
  | { type: "token"; payload: { text: string } }
  | { type: "citation"; payload: Citation }
  | { type: "done"; payload: Record<string, never> }
  | { type: "error"; payload: { message: string } };

export type IngestionJob = {
  id: number;
  tenant_id: number;
  project_id: number;
  source_type: "document" | "video" | "email";
  source_name: string;
  source_url?: string | null;
  storage_provider?: string | null;
  status: string;
  created_at: string;
};
