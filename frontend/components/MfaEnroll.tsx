"use client";

import { QRCodeSVG } from "qrcode.react";

/** First-login TOTP enrollment: QR code plus the secret/URI for manual entry. */
export function MfaEnroll({ secret, otpauthUri }: { secret: string; otpauthUri: string }) {
  return (
    <section aria-labelledby="enroll-title" className="space-y-4">
      <h2 id="enroll-title" className="text-base font-semibold">
        2단계 인증 등록
      </h2>
      <p className="text-sm text-muted-foreground">
        인증 앱(Google Authenticator, Microsoft Authenticator 등)으로 아래 QR 코드를 스캔한 뒤, 앱에 표시된 6자리 코드를
        입력하세요.
      </p>
      <div className="flex justify-center rounded-md border border-border bg-white p-3">
        <QRCodeSVG value={otpauthUri} size={176} role="img" aria-label="2단계 인증 등록용 QR 코드" />
      </div>
      <div>
        <p className="text-sm font-medium">QR 코드를 스캔할 수 없는 경우 수동 입력 키</p>
        <p className="mt-1 break-all rounded-md bg-muted px-3 py-2 font-mono text-sm tracking-wider">{secret}</p>
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">otpauth 주소 보기</summary>
        <p className="mt-2 break-all rounded-md bg-muted px-3 py-2 font-mono text-xs">{otpauthUri}</p>
      </details>
    </section>
  );
}
