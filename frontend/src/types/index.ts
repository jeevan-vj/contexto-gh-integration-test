export type Tenant = { id: number; name: string };
export type Project = { id: number; tenant_id: number; name: string };

export type Citation = {
  source_name: string;
  source_type: "document" | "video" | "email";
  snippet: string;
  page?: number | null;
  start_time?: number | null;
  end_time?: number | null;
};

export type StreamEvent =
  | { type: "token"; payload: { text: string } }
  | { type: "citation"; payload: Citation }
  | { type: "done"; payload: Record<string, never> }
  | { type: "error"; payload: { message: string } };
