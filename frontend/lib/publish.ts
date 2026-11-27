/**
 * 공개 화면 갱신 (GitHub Pages snapshot of the public dashboard, docs/21).
 *
 * SECURITY: the GitHub token never passes through a query, a mutation's `variables`, a URL, storage,
 * console output, a toast or an error text: it is sent once with a plain apiFetch from component
 * state and the server never returns it (only `token_configured` / `token_source`).
 */
import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "./api";
import { errorMessage } from "./errors";

export interface PublishStatus {
  target: { repo: string; branch: string; path: string };
  token_configured: boolean;
  token_source: "STORED" | "ENV" | null;
  min_cell: number;
  last_published: { at: string; sha256: string; commit: string | null; generated_at: string; unchanged: boolean } | null;
  breaker: { open: boolean; retry_after_s: number; failures: number };
}

export interface PublishPreview {
  generated_at: string;
  sha256: string;
  /** the exact file that a confirm publishes (canonical JSON) */
  content: string;
  publishable: boolean;
  refusals: string[];
  target: PublishStatus["target"];
  min_cell: number;
}

export interface PublishResult {
  ok: boolean;
  unchanged: boolean;
  sha256: string;
  generated_at: string;
  commit: string | null;
  status: PublishStatus;
}

export const PUBLISH_STATUS_KEY = ["admin", "publish", "status"] as const;

export const fetchPublishStatus = () => apiFetch<PublishStatus>("/api/admin/publish/status");
export const usePublishStatus = (enabled: boolean) =>
  useQuery({ queryKey: PUBLISH_STATUS_KEY, queryFn: fetchPublishStatus, enabled, staleTime: 10_000 });

export const previewPublish = () => apiFetch<PublishPreview>("/api/admin/publish/preview", { method: "POST" });

export const confirmPublish = (p: Pick<PublishPreview, "generated_at" | "sha256">) =>
  apiFetch<PublishResult>("/api/admin/publish", { method: "POST", body: { generated_at: p.generated_at, sha256: p.sha256 } });

/** SUPER_ADMIN: store the token (encrypted server-side). The response never contains it. */
export const saveToken = (token: string) => apiFetch<PublishStatus>("/api/admin/publish/token", { method: "POST", body: { token } });
export const deleteToken = () => apiFetch<PublishStatus>("/api/admin/publish/token", { method: "DELETE" });

const MESSAGES: Record<string, string> = {
  mock_data_present: "시험(MOCK) 데이터가 포함되어 있어 공개할 수 없습니다. 시험 데이터를 정리한 뒤 다시 시도하세요.",
  no_snapshot: "아직 산정 결과가 없어 공개할 수 없습니다.",
  preview_stale: "미리보기 이후 자료가 바뀌었거나 미리보기가 오래되었습니다. 다시 미리보기를 확인하세요.",
  invalid_generated_at: "미리보기를 다시 확인하세요.",
  token_not_configured: "GitHub 토큰이 설정되어 있지 않습니다. 최고관리자가 토큰을 등록해야 합니다.",
  stored_token_unreadable: "저장된 GitHub 토큰을 읽을 수 없습니다. 최고관리자가 토큰을 다시 등록하세요.",
  circuit_open: "GitHub 연결 실패가 반복되어 잠시 멈췄습니다. 10분 뒤 다시 시도하세요.",
  github_unauthorized: "GitHub이 토큰을 거부했습니다. 토큰 만료·권한(Contents 쓰기)을 확인하세요.",
  github_forbidden: "GitHub이 요청을 거부했습니다. 토큰 권한(Contents 쓰기)을 확인하세요.",
  github_not_found: "저장소 또는 gh-pages 브랜치를 찾을 수 없습니다. Pages 배포가 한 번 이상 실행되었는지 확인하세요.",
  github_rejected: "GitHub이 파일을 받아들이지 않았습니다.",
  github_conflict: "동시에 다른 변경이 있었습니다. 잠시 후 다시 시도하세요.",
  github_rate_limited: "GitHub 요청 한도에 걸렸습니다. 잠시 후 다시 시도하세요.",
  github_unavailable: "GitHub에 일시적인 문제가 있습니다. 잠시 후 다시 시도하세요.",
  network_error: "GitHub에 연결하지 못했습니다. 네트워크를 확인하세요.",
  unsafe_endpoint: "GitHub 주소 확인에 실패했습니다(안전하지 않은 주소).",
  publish_in_progress: "다른 갱신이 진행 중입니다. 잠시 후 다시 시도하세요.",
};

export function publishMessage(codeOrError: unknown): string {
  const code = codeOrError instanceof ApiError ? codeOrError.code : typeof codeOrError === "string" ? codeOrError : "";
  return MESSAGES[code] ?? errorMessage(codeOrError);
}
