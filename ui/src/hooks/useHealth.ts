import { useQuery } from "@tanstack/react-query";
import { fetchApi } from "../api/client";

export interface HealthResponse {
  status: string;
  version: string;
  database_connected: boolean;
  auth_required: boolean;
  /** The collection a first visit opens on (`arango-er ui --collection`). */
  default_collection?: string | null;
}

/** The server's health, shared by the shell's banners and the collection picker. */
export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => fetchApi<HealthResponse>("/api/health"),
    retry: false,
    refetchInterval: 30_000,
  });
}
