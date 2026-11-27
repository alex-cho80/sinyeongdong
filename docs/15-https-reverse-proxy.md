# 15a. HTTPS 리버스 프록시 가이드

`docs/15-deployment-operations.md`의 보충 문서. 운영 compose(`docker-compose.yml + docker-compose.prod.yml`) 앞에 TLS를 끝내는(terminate) 리버스 프록시를 두는 방법이다.

표시: ✔ = 2026-11-28 자체 compose 프로젝트(`opsvp`, 서브넷 `10.89.93.0/24`)에서 **자체 서명 인증서(Caddy 내부 CA)**로 실제 실행해 확인 · ⚠ = 확인하지 않음(코드·문서에서 도출). 실제 도메인·공인 인증서·외부 네트워크(LAN/인터넷)에서의 접속은 **시험하지 않았다**. 원문 출력은 `docs/17` §V.3.

## 1. 왜 필요한가

- 세션 쿠키는 항상 `Secure; HttpOnly; SameSite=strict`다. 브라우저는 `http://localhost`에서만 예외로 저장하므로, **LAN IP·도메인으로 접속하려면 HTTPS가 필수**다(없으면 로그인이 안 된다).
- 공개 화면도 비밀번호·세션은 없지만 관리자 화면과 같은 서버이므로 같은 TLS 뒤에 둔다.

## 2. 구성

```
브라우저 ──HTTPS:443──▶ TLS 프록시 (Caddy, compose 네트워크 고정 IP = PROXY_IP)
                          │  X-Forwarded-For: <브라우저 IP>   (클라이언트가 보낸 값은 버림)
                          ▼
                       Next 서버 frontend:3000 (server.mjs, 호스트 포트 공개 안 함)
                          │  X-Forwarded-For: <브라우저 IP>, <PROXY_IP>   (peer를 덧붙임)
                          ▼
                       backend:8000 (expose만; uvicorn이 FRONTEND_IP·PROXY_IP만 신뢰)
                          ▼
                       db:5432 (공개 안 함)
```

- 호스트에 열리는 포트는 **프록시의 443(그리고 인증서 발급·리디렉트용 80)뿐**이다. Next의 3000은 compose 네트워크 안에서만 닿는다(✔ `docker port`에 아무것도 없음, 호스트에서 `curl :3193` 연결 실패).
- 백엔드 8000·DB 5432는 원래부터 공개하지 않는다(✔).

## 3. Caddy 예시 (✔ 자체 서명으로 시험함)

저장소 루트에 두 파일을 만든다(예시이며 저장소에는 포함하지 않았다 — 운영 서버에서 만든다).

`deploy/Caddyfile`:

```caddyfile
{
	# 공인 인증서(ACME)를 쓰면 아래 두 줄을 지우고 email을 넣는다:  email ops@example.org
	auto_https disable_redirects   # 시험용: 80 리디렉트 끔. 운영에서는 이 줄을 지운다(80→443 자동 리디렉트)
	admin off
}

{$SITE_ADDRESS:localhost}:443 {
	tls internal   # 시험용 자체 서명. 운영: 이 줄을 지우면 ACME(공인), 또는  tls /certs/fullchain.pem /certs/privkey.pem

	# 백엔드 가져오기 한도 5 MB + multipart 여유. 그 이상은 프록시에서 거절
	request_body {
		max_size 6MB
	}

	header {
		Strict-Transport-Security "max-age=31536000"
		-Server
	}

	reverse_proxy frontend:3000 {
		# trusted_proxies를 두지 않음 = 클라이언트가 보낸 X-Forwarded-For를 버리고 실제 접속 IP로 바꿈
		transport http {
			dial_timeout 5s
			# 구역 동기화 최대 1800초(NEXT_PROXY_TIMEOUT_MS) + 여유
			response_header_timeout 1860s
			read_timeout 1860s
		}
	}

	log {
		output stdout
		format console
	}
}
```

`docker-compose.https.yml` (세 번째 override):

```yaml
services:
  backend:
    environment:
      # Next(FRONTEND_IP)와 TLS 프록시(PROXY_IP)만 신뢰하는 홉. '*' 금지(설정 단계에서 거부)
      FORWARDED_ALLOW_IPS: ${FRONTEND_IP:-10.89.30.10},${PROXY_IP:-10.89.30.20}

  frontend:
    ports: !reset []      # Next는 호스트에 공개하지 않는다(프록시만 접근)

  caddy:
    image: caddy:2.8.4-alpine     # 태그 고정(운영은 digest까지 고정 권장)
    restart: unless-stopped
    depends_on:
      frontend:
        condition: service_healthy
    environment:
      SITE_ADDRESS: ${SITE_ADDRESS:-localhost}
    ports:
      - "${HTTPS_BIND:-443}:443"
      # 공인 인증서(ACME HTTP-01)·80→443 리디렉트를 쓰면:  - "80:80"
    volumes:
      - ${CADDYFILE:-./deploy/Caddyfile}:/etc/caddy/Caddyfile:ro
      - caddy_data:/data        # 인증서·개인키: 백업 대상, 권한 주의
      - caddy_config:/config
    networks:
      app:
        ipv4_address: ${PROXY_IP:-10.89.30.20}   # APP_SUBNET 안, FRONTEND_IP와 다른 주소

volumes:
  caddy_data:
  caddy_config:
```

기동:

```bash
# .env: SITE_ADDRESS=consent.example.org  PROXY_IP=10.89.30.20  (APP_SUBNET 안)
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.https.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.https.yml exec backend \
  sh -c 'echo $FORWARDED_ALLOW_IPS'      # 두 주소가 보여야 한다
```

**주의:** 이후 모든 compose 명령(`exec`, `backup.sh`의 `COMPOSE_FILES` 등)에 같은 세 파일을 넘긴다. 두 파일만 넘겨 `up`하면 백엔드가 `FORWARDED_ALLOW_IPS=FRONTEND_IP`로 다시 만들어지고 프론트 포트가 다시 공개된다(아래 §5 음성 대조처럼 모든 방문자가 프록시 IP 하나로 보인다).

### 3.1 시험한 것 (✔, 자체 서명, 호스트 `127.0.0.1:8443`)

| 항목 | 결과 |
|---|---|
| Caddy 내부 루트 인증서로 검증(`curl --cacert root.crt`, `-k` 없이) | `200`, `ssl_verify_result 0`, HTTP/2 |
| 응답 헤더 | `strict-transport-security: max-age=31536000` 추가, CSP·`X-Frame-Options`·`X-Content-Type-Options`·`Referrer-Policy`·`Permissions-Policy`는 Next가 보낸 값 **그대로**(프록시가 바꾸지 않음) |
| 로그인 | `Set-Cookie: sid=…; HttpOnly; Max-Age=3600; Path=/; SameSite=strict; Secure` (HTTPS에서 발급) |
| 평문 http로 443 접속 | `400` |
| 클라이언트 IP | 호스트(`10.89.93.1`)·컨테이너 `10.89.93.50`·`10.89.93.51`이 백엔드 접근 로그에 **각각** 찍힘. `X-Forwarded-For: 6.6.6.6`/`7.7.7.7` 위조는 무시됨 |
| 음성 대조: `FORWARDED_ALLOW_IPS`에 프록시 주소 없음 | 호스트·컨테이너 모두 `10.89.93.20`(프록시) **한 주소**로 보임 → 공개 한도가 한 버킷 |
| Next 포트 비공개 | `docker port` 비어 있음, 호스트에서 연결 실패 |
| 5 MB 초과 업로드 | 항상 거절되지만 상태 코드가 실행마다 `413`/`500`/`502`로 다름(§7) |

시험하지 않은 것(⚠): 공인 인증서(ACME) 발급·갱신, 80→443 리디렉트, 실제 도메인, LAN/인터넷 클라이언트, 30분짜리 긴 요청의 프록시 통과, HTTP/3(UDP 443).

## 4. nginx 예시 (⚠ 시험하지 않음)

호스트에 nginx를 설치해 쓰는 경우. 이때 Next가 보는 peer는 **compose 네트워크 게이트웨이**(예: `APP_SUBNET`이 `10.89.30.0/24`면 보통 `10.89.30.1`)다.

```nginx
# /etc/nginx/conf.d/consent.conf  (⚠ 미검증 예시)
server {
    listen 80;
    server_name consent.example.org;
    return 301 https://$host$request_uri;
}
server {
    listen 443 ssl;
    http2 on;
    server_name consent.example.org;
    ssl_certificate     /etc/ssl/consent/fullchain.pem;
    ssl_certificate_key /etc/ssl/consent/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    add_header Strict-Transport-Security "max-age=31536000" always;
    server_tokens off;
    client_max_body_size 6m;          # Content-Length로 미리 거절 → 413 (백엔드 한도 5 MB)

    location / {
        proxy_pass http://127.0.0.1:3000;            # FRONTEND_PORT=127.0.0.1:3000 으로 바인드
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;   # $proxy_add_x_forwarded_for 아님: 클라이언트 값 버림
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 1860s;                     # 구역 동기화 최대 1800초 + 여유
        proxy_send_timeout 1860s;
        proxy_buffering off;
    }
}
```

- `.env`: `FRONTEND_PORT=127.0.0.1:3000` — compose 포트 문자열이 `127.0.0.1:3000:3000`이 되어 **루프백에만** 바인드된다(✔ `FRONTEND_PORT=127.0.0.1:3193`으로 확인: `docker port` = `127.0.0.1:3193`, 호스트의 다른 주소로는 연결 실패).
- 백엔드 신뢰 주소: compose 게이트웨이를 넣어야 한다. 그런데 게이트웨이 주소는 **호스트에서 들어오는 모든 연결**(같은 호스트의 다른 사용자·프로세스 포함)의 출발 주소이기도 하다 → 프론트 포트를 반드시 루프백에 묶고 호스트 로그인 사용자를 제한한다. 실제 게이트웨이 주소는 백엔드 접근 로그로 **실측**한다(✔ 이번 시험에서 호스트 연결은 `10.89.93.1:0`으로 기록됨).
- `docker-compose.prod.yml`의 `FORWARDED_ALLOW_IPS`는 `FRONTEND_IP` 하나로 고정되어 있으므로 Caddy 예시처럼 override 파일로 `FORWARDED_ALLOW_IPS: ${FRONTEND_IP},10.89.30.1`을 넣는다(`.env`의 값은 compose `environment:`에 진다).

## 5. X-Forwarded-For 신뢰 모델

1. 프록시는 클라이언트가 보낸 `X-Forwarded-For`를 **버리고** 실제 접속 IP 하나로 만든다(Caddy: `trusted_proxies` 미설정 시 기본 동작 ✔, nginx: `$remote_addr` ⚠).
2. `server.mjs`가 자기 peer(= 프록시)를 덧붙인다: `"<브라우저 IP>, <프록시 IP>"`.
3. uvicorn은 직접 연결한 peer(= Next, `FRONTEND_IP`)가 신뢰 목록에 있을 때만 헤더를 보고, 오른쪽부터 신뢰 주소(프록시)를 건너뛰어 **첫 번째 신뢰되지 않은 주소**를 클라이언트로 쓴다.
4. 프록시 앞에 CDN·다른 로드밸런서가 또 있으면: 프록시에 그 대역을 `trusted_proxies`(nginx `set_real_ip_from`)로 주고, 백엔드 `FORWARDED_ALLOW_IPS`에도 추가한다(⚠). 신뢰하는 홉을 늘릴수록 그 홉에 직접 닿는 누구나 IP를 위조할 수 있다.
5. `FORWARDED_ALLOW_IPS='*'`는 설정 단계에서 거부된다.

### 레이트리밋·잠금 버킷에 주는 영향

| 설정 | 결과 |
|---|---|
| 올바름(프록시 주소 포함) | 공개 요약 한도(`PUBLIC_RATE_LIMIT`, 캐시 미스만)와 로그인 잠금(이메일+IP 키)이 **방문자별**로 계산 |
| 프록시 주소 누락 | **오류 없이** 모든 방문자가 프록시 IP 하나로 보임 → 공개 한도 60회/분을 전체가 나눠 씀(방문자가 많으면 `429`), 로그인 실패 카운트도 이메일별로 합쳐짐 |
| 같은 공인 IP(공유기·NAT) 뒤의 여러 주민 | 한 사람으로 집계됨(어느 설정이든 같음). 캐시(60초)가 있어 보통 문제 없음 |

배포 직후 백엔드 접근 로그(`docker compose … logs backend`)에서 **서로 다른 클라이언트 IP**가 찍히는지 확인한다. 프록시 IP만 보이면 설정 오류다.

## 6. CSP · 헤더 · WebSocket

- CSP와 보안 헤더는 **Next(`next.config.ts`)가 보낸다.** 프록시에서 CSP를 추가하거나 바꾸지 않는다(두 번째 CSP 헤더는 두 정책의 교집합이 되어 화면이 깨질 수 있다). 프록시가 더하는 것은 HSTS뿐이다(✔ 헤더 비교).
- HSTS: 처음에는 `max-age=300` 같은 짧은 값으로 시작해 확인한 뒤 1년으로 올리는 것을 권장. `includeSubDomains`·`preload`는 그 도메인의 모든 하위 도메인이 HTTPS일 때만.
- WebSocket은 **운영에서 쓰지 않는다**(개발 서버 HMR 전용, 운영 CSP `connect-src 'self'`에 ws: 없음). 프록시에 업그레이드 설정이 필요 없다.

## 7. 업로드 크기

- 백엔드: `/api/admin/imports`는 5 MB(`upload_guard`가 실제로 받은 바이트를 세어 `413`), GIS 업로드는 5 MB + 64 KB.
- 프록시는 6 MB로 둔다(백엔드보다 약간 크게: 백엔드의 한국어 `413` 메시지가 화면에 나오도록, 그리고 큰 본문이 Next까지 가지 않도록).
- ✔ 관찰(이번 시험): Next에 직접 5.6 MB·7 MB → `413 {"detail":"file too large (max 5 MB)"}`, 20 MB → 연결 리셋. **Caddy를 거치면** 7 MB·20 MB가 실행마다 `413`/`500`/`502`로 달랐다(백엔드가 5 MB에서 끊으면 Next 프록시가 `EPIPE`를 내고 `500`이 됨). 어느 경우든 저장되지 않지만 화면 문구가 "파일이 너무 큼" 대신 일반 오류일 수 있다 — `docs/17` §V 결함 목록. Caddy `request_body max_size`는 본문을 읽는 도중에만 적용되어 이 경우 먼저 동작하지 않았다. nginx `client_max_body_size`는 `Content-Length`로 미리 `413`을 준다(⚠ 미검증).

## 8. 시간 제한

- 구역 동기화는 한 요청 안에서 최대 1800초 동기로 실행되고, Next 프록시 제한은 `NEXT_PROXY_TIMEOUT_MS`(기본 1,800,000 ms)다. **TLS 프록시의 응답 대기 시간은 그보다 길어야 한다**(Caddy `response_header_timeout`/`read_timeout 1860s`, nginx `proxy_read_timeout 1860s`). 짧으면 동기화는 서버에서 계속 도는데 브라우저는 `504`를 받는다(⚠ 긴 요청 자체는 시험하지 않음).
- Caddy의 기본값은 응답 대기 제한이 없다. 그래도 명시해 두는 편이 안전하다.

## 9. IP·포트 노출과 방화벽

| 포트 | 노출 |
|---|---|
| 443/tcp (프록시) | 접속을 허용할 범위(내부망만이면 그 대역만) |
| 80/tcp | ACME HTTP-01 발급·80→443 리디렉트를 쓸 때만 |
| 3000 (Next) | 공개하지 않음(Caddy 예시) 또는 `127.0.0.1`에만(nginx 예시) |
| 8000 (백엔드), 5432 (DB) | 공개하지 않음(운영 override 기본값 ✔) |

- **Linux 호스트:** Docker가 공개한 포트는 `iptables`의 DOCKER 체인을 타므로 **ufw/firewalld 규칙을 우회한다.** 공개 범위를 제한하려면 바인드 주소(`127.0.0.1:` 또는 특정 NIC IP)로 묶거나 `DOCKER-USER` 체인에 규칙을 넣는다(⚠ 이 저장소에서 시험하지 않음). 예: `iptables -I DOCKER-USER -i eth0 -p tcp --dport 443 ! -s 192.168.0.0/24 -j DROP`.
- **WSL2 + Windows 호스트:** WSL2의 Docker가 연 포트가 LAN에서 보이려면 Windows 쪽 설정이 필요하다(⚠ 이 저장소에서 시험하지 않음).
  - mirrored 네트워킹(`.wslconfig`의 `networkingMode=mirrored`): Hyper-V 방화벽이 기본으로 인바운드를 막을 수 있다 → 관리자 PowerShell에서 443만 허용하는 규칙을 만든다(예: `New-NetFirewallHyperVRule -Name consent-https -DisplayName "consent https" -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 443`) 그리고 Windows Defender 방화벽에도 443 인바운드 허용.
  - NAT 네트워킹(기본): `netsh interface portproxy add v4tov4 listenport=443 listenaddress=0.0.0.0 connectport=443 connectaddress=<WSL IP>` + 방화벽 규칙. 이 경우 백엔드에 보이는 IP가 모두 portproxy(Windows) 주소가 되어 **방문자 구분이 사라진다** → 가능하면 mirrored 모드 또는 Linux 호스트를 쓴다.
  - Windows가 절전·재부팅하면 WSL과 컨테이너가 멈춘다: 서비스용 상시 서버로는 Linux 호스트를 권장한다.
- 관리자 화면을 인터넷에 열 필요가 없다면 443을 내부망/VPN 대역으로만 허용하는 것이 가장 큰 위험 감소다(공개 화면만 외부에 필요하면 별도 결정 — `docs/12`).

## 10. 로그와 개인정보

- 프록시·백엔드 접근 로그에는 **클라이언트 IP와 요청 URL 전체(쿼리 문자열 포함)**가 남는다(✔ 백엔드 로그에 `GET /api/health?from=host`처럼 기록됨). 관리자 검색(`q=`)에는 **소유자 이름·주소**가 들어갈 수 있다 → 접근 로그도 개인정보로 다룬다: 보존 기간을 짧게(예: 30일), 접근 권한 제한, 외부 로그 서비스로 보낼 때는 쿼리 문자열 제거.
- Caddy의 `log`는 요청 헤더까지 기록한다(✔ 로그에 `User-Agent`·`Content-Type` 등이 보임). `Cookie`·`Authorization` 값은 Caddy가 기본으로 가린다고 문서화되어 있으나 이번 시험의 요청에는 쿠키가 없어 **확인하지 못했다**(⚠). 운영 전에 로그인한 브라우저 요청 한 건의 로그에 `sid` 값이 없는지 확인한다. 필요 없으면 `log` 블록을 빼거나 헤더 기록을 끈다.

## 11. 운영 체크리스트 (프록시)

1. 인증서: 공인(ACME 또는 기관 인증서) — 자체 서명은 시험용.
2. `FORWARDED_ALLOW_IPS` = `FRONTEND_IP,<프록시 주소>` 를 override로 넣고 `exec backend sh -c 'echo $FORWARDED_ALLOW_IPS'`로 확인.
3. Next 포트 비공개(또는 루프백), 백엔드·DB 비공개 확인: `docker compose … ps`.
4. 서로 다른 두 기기에서 접속 → 백엔드 접근 로그의 IP가 다른지 확인.
5. `curl -sI https://<도메인>/` → HSTS 1개, CSP 1개(Next 값 그대로).
6. 로그인 → 쿠키 `Secure` 확인, 관리자 화면 동작.
7. 5 MB 초과 파일 업로드 → 거절되는지(상태 코드는 §7 참조).
8. 방화벽: 443(필요 시 80)만 허용, Docker의 ufw 우회 확인.
9. 접근 로그 보존 기간 설정.
