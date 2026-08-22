/**
 * Typed HTTP client for server-side consumption of the admin API.
 *
 * IMPORTANT: This module can only be used in Server Components and Route Handlers.
 * Never import this file in a "use client" component — all communication
 * between the frontend and the API happens on the server, protected by the
 * internal service token.
 *
 * The frontend (Next.js) does a server-side fetch to the API (FastAPI) using
 * INTERNAL_SERVICE_TOKEN. This is separate from user authentication (Better Auth).
 */
import "server-only";
import { ensureFrontendRuntimeConfig } from "@/lib/runtime-config";

// --- API response types ---

export interface Chat {
  phone_number: string;
  agent_id: string;
  thread_id: string;
  last_message: string;
  last_message_at: string | null;
  message_count: number;
  created_at: string | null;
}

export interface ChatsResponse {
  chats: Chat[];
  total: number;
  limit: number;
  offset: number;
}

export interface Message {
  id: number;
  agent_id: string;
  incoming_message: string;
  media_type: string | null;
  normalized_input: string | null;
  media_processing_status: string | null;
  response: string | null;
  status: string;
  created_at: string | null;
  processed_at: string | null;
  media_processing_error: string | null;
  error: string | null;
}

export interface ChatMessagesResponse {
  phone_number: string;
  messages: Message[];
}

export interface AgentsResponse {
  agents: string[];
}

export interface MetricsResponse {
  total_today: number;
  failures_today: number;
  avg_processing_time_seconds: number | null;
  queue_size: number;
}

export interface QueueMessage {
  id: number;
  phone_number: string;
  agent_id: string;
  incoming_message: string;
  status: string;
  created_at: string | null;
  attempts: number;
  error: string | null;
}

export interface QueueResponse {
  counters: {
    queued: number;
    processing: number;
    done: number;
    failed: number;
  };
  messages: QueueMessage[];
}

// --- Configuration ---

// Internal API URL — uses the service name in Docker (http://api:8000),
// localhost directly in local dev
const API_URL = process.env.INTERNAL_API_URL || "http://localhost:8000";
const SERVICE_TOKEN = process.env.INTERNAL_SERVICE_TOKEN || "";

// --- Base fetch function ---

async function apiFetch<T>(path: string): Promise<T> {
  ensureFrontendRuntimeConfig();

  const url = `${API_URL}${path}`;

  const response = await fetch(url, {
    headers: {
      Authorization: `Bearer ${SERVICE_TOKEN}`,
    },
    // Disables caching for real-time operational data
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(
      `API error: ${response.status} ${response.statusText} (${path})`
    );
  }

  return response.json() as Promise<T>;
}

function toNumber(value: unknown): number {
  if (typeof value === "number") {
    return value;
  }

  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (!Number.isNaN(parsed)) {
      return parsed;
    }
  }

  return 0;
}

function toNullableNumber(value: unknown): number | null {
  if (value === null || value === undefined) {
    return null;
  }

  if (typeof value === "number") {
    return value;
  }

  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    if (!Number.isNaN(parsed)) {
      return parsed;
    }
  }

  return null;
}

function normalizeMetricsResponse(data: unknown): MetricsResponse {
  const metrics =
    typeof data === "object" && data !== null
      ? (data as Record<string, unknown>)
      : {};

  return {
    total_today: toNumber(metrics.total_today),
    failures_today: toNumber(metrics.failures_today),
    avg_processing_time_seconds: toNullableNumber(
      metrics.avg_processing_time_seconds
    ),
    queue_size: toNumber(metrics.queue_size),
  };
}

// --- Typed functions ---

export async function getAgents(): Promise<AgentsResponse> {
  return apiFetch<AgentsResponse>("/api/agents");
}

export async function getChats(
  limit: number = 20,
  offset: number = 0
): Promise<ChatsResponse> {
  return apiFetch<ChatsResponse>(
    `/api/chats?limit=${limit}&offset=${offset}`
  );
}

export async function getChatMessages(
  phone: string,
  limit: number = 50,
  offset: number = 0
): Promise<ChatMessagesResponse> {
  return apiFetch<ChatMessagesResponse>(
    `/api/chats/${encodeURIComponent(phone)}?limit=${limit}&offset=${offset}`
  );
}

export async function getMetrics(): Promise<MetricsResponse> {
  const data = await apiFetch<unknown>("/api/metrics");
  return normalizeMetricsResponse(data);
}

export async function getQueue(): Promise<QueueResponse> {
  return apiFetch<QueueResponse>("/api/queue");
}
