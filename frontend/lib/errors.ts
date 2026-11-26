import { ApiError } from "./api";

export const FALLBACK_MESSAGE = "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.";

/**
 * Backend `detail` codes -> user-facing Korean text. Unknown codes fall back to
 * a generic message: raw backend strings are never shown to the user.
 * Login failures are deliberately one message: it must not reveal whether the
 * password, the account or the TOTP code was wrong.
 */
const MESSAGES: Record<string, string> = {
  "invalid credentials": "이메일 또는 비밀번호, 인증 코드가 올바르지 않습니다.",
  "too many attempts, try again later": "시도 횟수가 너무 많습니다. 잠시 후 다시 시도해 주세요.",
  rate_limited: "요청이 너무 많습니다. 잠시 후 다시 시도해 주세요.",
  "not authenticated": "로그인이 필요합니다. 다시 로그인해 주세요.",
  forbidden: "이 작업을 수행할 권한이 없습니다.",
  "csrf token missing or invalid": "보안 토큰이 만료되었습니다. 페이지를 새로고침한 뒤 다시 시도해 주세요.",
  "mfa already enrolled": "이미 2단계 인증이 등록되어 있습니다.",
  "mfa enrollment required": "2단계 인증 등록이 필요합니다.",
  "user already exists": "이미 존재하는 사용자입니다.",
  "file too large (max 5 MB)": "파일이 너무 큽니다. (최대 5 MB)",
  "request body too large (max 10 MB)": "파일이 너무 큽니다. (최대 10 MB)",
  validation_error: "입력값을 확인해 주세요.",
};

const BY_STATUS: Record<number, string> = {
  401: MESSAGES["not authenticated"]!,
  403: MESSAGES.forbidden!,
  404: "요청한 항목을 찾을 수 없습니다.",
  413: "파일이 너무 큽니다.",
  422: MESSAGES.validation_error!,
  429: MESSAGES["too many attempts, try again later"]!,
};

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return MESSAGES[error.code] ?? BY_STATUS[error.status] ?? FALLBACK_MESSAGE;
  return FALLBACK_MESSAGE;
}
