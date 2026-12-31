import type { DirectPredictionResponse } from "./materialsPredictionApi";
import { API_BASE_URL } from "./api";
import { getAccessToken } from "./session";

export type Step = { step: string; status: string; ms?: number; code?: string | null; message?: string; data?: Record<string, unknown> };
export type GenerationResult = {
  success: boolean; cif_string?: string; notes?: string; final_space_group?: string;
  retrieved_from?: string; total_elapsed_seconds?: number; representation?: string; is_ordered?: boolean;
  evidence?: Record<string, unknown>;
};
export type Job = {
  id: string; kind: "cif" | "prediction"; formula: string; status: "queued" | "running" | "completed" | "failed";
  steps: Step[]; result?: GenerationResult & Partial<DirectPredictionResponse>; error?: string; read: boolean; created_at: string;
};

export async function workflow<T>(path: string, body?: unknown): Promise<T> {
  const token = getAccessToken();
  if (!token) throw new Error("Sign in to use stored workflows.");
  const response = await fetch(API_BASE_URL + "/api/workflows" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Workflow request failed.");
  return data as T;
}
