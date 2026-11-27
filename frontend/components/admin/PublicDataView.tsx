"use client";

import { useIsMutating, useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { BoundaryUpload } from "@/components/admin/BoundaryUpload";
import { ConnectionCard } from "@/components/admin/ConnectionCard";
import { DistrictForm } from "@/components/admin/DistrictForm";
import { DistrictSyncReport } from "@/components/admin/DistrictSyncReport";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { ParcelListStatus } from "@/components/admin/ParcelListStatus";
import { CoOwnerRefFetch } from "@/components/admin/CoOwnerRefFetch";
import { ParcelShapeFetch } from "@/components/admin/ParcelShapeFetch";
import { ParcelVerification } from "@/components/admin/ParcelVerification";
import { StatusBadge } from "@/components/admin/StatusBadge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { apiFetch } from "@/lib/api";
import {
  CONNECTIONS_KEY,
  KIND_LABELS,
  PROVIDER_FOR_KIND,
  REAL_KINDS,
  connectionErrorMessage,
  pickConnection,
  useConnections,
  useTemplates,
  type Connection,
  type RealKind,
  type SyncReport,
} from "@/lib/connections";
import { useDashboard } from "@/lib/dashboard";
import { DISTRICTS_KEY, gisStatusKey, useDistricts, useGisStatus } from "@/lib/districts";
import { errorMessage } from "@/lib/errors";
import { hasRole, useSession } from "@/lib/session";

/** keyed so the running sync is visible from any mount of this screen (app-level QueryClient) */
export const DISTRICT_SYNC_KEY = ["district-sync"] as const;
/** backend district sync deadline (sync_service: 1800 s) */
export const SYNC_MAX_MINUTES = 30;

const TILES: { kind: RealKind; number: string; title: string; note: string }[] = [
  { kind: "ADDRESS", number: "02", title: "주소 API", note: "주소 검색만으로 구역 경계나 세대수를 확정할 수 없습니다." },
  {
    kind: "BUILDING_REGISTER",
    number: "03",
    title: "건축물대장 조회",
    note: "'빌라'라는 이름만으로 다세대·연립을 결정하지 않습니다. 한 필지의 복수 건물 및 부속지번을 추가 대조해야 합니다.",
  },
  { kind: "LAND_REGISTER", number: "04", title: "토지대장", note: "토지 속성(지목·면적)만 조회하며 소유자 정보는 수집하지 않습니다." },
];

type Panel = "district" | "boundary" | "parcels" | null;

const isUsable = (c: Connection | undefined) => !!c && c.enabled && c.has_key;

export function PublicDataView() {
  const qc = useQueryClient();
  const { user } = useSession();
  const role = user?.role;
  const canAdmin = hasRole(user, "SUPER_ADMIN", "ADMIN");
  const canCreateMock = hasRole(user, "SUPER_ADMIN");

  const connections = useConnections();
  const templates = useTemplates();
  const districts = useDistricts();
  const district = districts.data?.[0];
  const gis = useGisStatus(district?.id);
  const dashboard = useDashboard();
  const dashOf = (kind: string) => dashboard.data?.connections.find((c) => c.service_kind === kind);

  const [panel, setPanel] = useState<Panel>(null);
  const [mockBusy, setMockBusy] = useState(false);
  const [mockError, setMockError] = useState<string | null>(null);
  // The district sync can run for many minutes (backend deadline 30 min). It lives in the app-level
  // QueryClient as a keyed mutation, so leaving this page neither cancels it nor loses its state:
  // coming back shows "진행 중" (or the report) from the mutation cache.
  const sync = useMutation({
    mutationKey: DISTRICT_SYNC_KEY,
    // { names: true } re-runs only the building-name step (주소 API, exact management number)
    mutationFn: (v: string | { districtId: string; names: true }) =>
      typeof v === "string"
        ? apiFetch<SyncReport>(`/api/admin/connections/sync-district/${v}`, { method: "POST" })
        : apiFetch<SyncReport>(`/api/admin/connections/fill-building-names/${v.districtId}`, { method: "POST" }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: CONNECTIONS_KEY });
      void qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
      void qc.invalidateQueries({ queryKey: ["public", "summary"] });
    },
  });
  const syncBusy = useIsMutating({ mutationKey: DISTRICT_SYNC_KEY }) > 0;
  const lastSync = useMutationState({
    filters: { mutationKey: DISTRICT_SYNC_KEY },
    select: (m) => ({ status: m.state.status, data: m.state.data as SyncReport | undefined, error: m.state.error }),
  }).at(-1);
  const report = lastSync?.status === "success" ? (lastSync.data ?? null) : null;
  const syncError = lastSync?.status === "error" ? connectionErrorMessage(lastSync.error) : null;
  const reasonsId = useId();

  const list = connections.data;
  const tpl = (kind: string) => templates.data?.find((t) => t.service_kind === kind);
  const mocks = (list ?? []).filter((c) => c.service_kind === "MOCK");

  const refreshDistrict = () => {
    void qc.invalidateQueries({ queryKey: DISTRICTS_KEY });
    void qc.invalidateQueries({ queryKey: gisStatusKey(district?.id) });
    void qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
  };

  async function addMock() {
    setMockBusy(true);
    setMockError(null);
    try {
      await apiFetch("/api/admin/connections", {
        method: "POST",
        body: { service_kind: "MOCK", provider: PROVIDER_FOR_KIND.MOCK, service_name: "시험용 연결 (가상 데이터)", enabled: true },
      });
      await qc.invalidateQueries({ queryKey: CONNECTIONS_KEY });
    } catch (e) {
      setMockError(connectionErrorMessage(e));
    } finally {
      setMockBusy(false);
    }
  }

  // ---- 05 prerequisites -----------------------------------------------------------------------
  const reasons: string[] = [];
  if (districts.isLoading || connections.isLoading) reasons.push("상태를 확인하는 중입니다.");
  else {
    if (!district) reasons.push("구역 정보를 먼저 입력하세요. (01 정비구역 경계)");
    else if (gis.isLoading) reasons.push("편입 필지 현황을 확인하는 중입니다.");
    else if (!gis.data || gis.data.official_parcels === 0) reasons.push("공식 편입 필지 목록을 먼저 가져오세요. (01 정비구역 경계)");
    for (const k of REAL_KINDS) {
      if (!isUsable(pickConnection(list, k))) reasons.push(`${KIND_LABELS[k]} 연결이 필요합니다. 인증키를 저장하고 사용 상태로 두세요.`);
    }
  }
  const canSync = reasons.length === 0 && !!district;
  // non-blocking: the backend only needs enabled + key, but a failed last test is worth a look
  const testFailed = REAL_KINDS.some((k) => pickConnection(list, k)?.status === "FAILED");

  function runSync() {
    if (!district || syncBusy) return;
    sync.mutate(district.id);
  }

  const canFillNames = !!district && !syncBusy && isUsable(pickConnection(list, "ADDRESS"));
  function runFillNames() {
    if (!district || !canFillNames) return;
    sync.mutate({ districtId: district.id, names: true });
  }

  const boundaryOk = gis.data?.boundary === "AVAILABLE";
  const loadError = connections.error ?? districts.error;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">공공데이터 연계</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          아래 순서대로 설정합니다. 인증키는 최고관리자만 입력할 수 있고, 저장한 뒤에는 다시 표시되지 않습니다(끝 4자리만 표시).
        </p>
      </div>

      {loadError && (
        <p role="alert" className="text-sm text-danger">
          {errorMessage(loadError)}
        </p>
      )}

      {/* 01 */}
      <section aria-labelledby="tile-boundary" className="rounded-lg border border-border bg-surface p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-start gap-3">
          <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
            01
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="tile-boundary" className="text-base font-semibold">
                01 정비구역 경계
              </h3>
              <StatusBadge kind={boundaryOk ? "SECURED" : "MISSING"} testId="status-BOUNDARY" />
            </div>
            <p className="mt-1 text-sm text-muted-foreground">
              구역 경계와 편입 필지는 고시·도면 등 공식 자료로 직접 올립니다. 주소·반경 검색으로 만들지 않습니다.
            </p>
          </div>
        </div>

        {districts.isLoading ? (
          <Skeleton className="mt-3 h-16 w-full" />
        ) : district ? (
          <dl className="mt-3 grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">구역 이름</dt>
            <dd>{district.name}</dd>
            <dt className="text-muted-foreground">지정 고시</dt>
            <dd className="whitespace-pre-wrap">{district.designation_notice || "미입력"}</dd>
            <dt className="text-muted-foreground">변경 고시</dt>
            <dd className="whitespace-pre-wrap">{district.change_notice || "미입력"}</dd>
            <dt className="text-muted-foreground">경계 버전</dt>
            <dd>{gis.data?.boundary_version ?? "없음"}</dd>
            <dt className="text-muted-foreground">공식 편입 필지</dt>
            <dd>{gis.isLoading ? "확인 중" : gis.data ? `${gis.data.official_parcels.toLocaleString("ko-KR")}필지` : "확인할 수 없음 (지도 기능이 꺼져 있습니다)"}</dd>
          </dl>
        ) : (
          <p className="mt-3 text-sm text-muted-foreground">아직 정비구역 정보가 없습니다.</p>
        )}
        {district && <ParcelListStatus district={district} onChanged={refreshDistrict} />}
        {district && (
          <div className="mt-3">
            <ParcelShapeFetch districtId={district.id} />
          </div>
        )}
        {district && (
          <div className="mt-3">
            <ParcelVerification districtId={district.id} />
          </div>
        )}
        {(districts.data?.length ?? 0) > 1 && <p className="mt-1 text-xs text-muted-foreground">구역이 여러 개입니다. 첫 번째 구역만 표시합니다.</p>}

        {canAdmin ? (
          <>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setPanel(panel === "district" ? null : "district")}>
                {district ? "구역 정보 수정" : "구역 정보 입력"}
              </Button>
              <Button type="button" variant="outline" size="sm" disabled={!district} onClick={() => setPanel(panel === "boundary" ? null : "boundary")}>
                경계 파일 업로드
              </Button>
              <Button type="button" variant="outline" size="sm" disabled={!district} onClick={() => setPanel(panel === "parcels" ? null : "parcels")}>
                공식 편입 필지 목록 가져오기
              </Button>
            </div>
            {!district && <p className="mt-2 text-xs text-muted-foreground">경계 업로드와 편입 필지 가져오기는 구역 정보를 저장한 뒤 사용할 수 있습니다.</p>}
            {panel === "district" && (
              <div className="mt-4">
                <DistrictForm
                  district={district}
                  onCancel={() => setPanel(null)}
                  onSaved={() => {
                    setPanel(null);
                    refreshDistrict();
                  }}
                />
              </div>
            )}
            {panel === "boundary" && district && (
              <div className="mt-4">
                <BoundaryUpload
                  districtId={district.id}
                  onCancel={() => setPanel(null)}
                  onDone={() => {
                    setPanel(null);
                    refreshDistrict();
                  }}
                />
              </div>
            )}
            {panel === "parcels" && district && (
              <div className="mt-4 rounded-md border border-border bg-muted/40 p-4">
                <h4 className="mb-1 text-sm font-semibold">공식 편입 필지 목록 가져오기</h4>
                <p className="mb-3 text-xs text-muted-foreground">
                  편입 필지 목록(PNU 19자리 열 필수, 편입 면적 열 선택)을 엑셀/CSV로 올립니다. 그 밖의 열은 무시됩니다(면적_m2 같은 열은 편입 면적으로 쓰지
                  않습니다 — 필요하면 열 이름 매핑으로 included_area_m2에 연결하세요). 승인하면 목록은 &apos;구청 미확인&apos; 상태가 됩니다.
                </p>
                <ImportWizard kind="district_parcels" label="공식 편입 필지 목록" columns={["pnu", "included_area_m2"]} extraFields={{ district_id: district.id }} sourceField onDone={refreshDistrict} />
              </div>
            )}
          </>
        ) : (
          <p className="mt-3 text-xs text-muted-foreground">구역 정보와 경계·편입 필지는 관리자만 수정할 수 있습니다.</p>
        )}
      </section>

      {/* 02-04 */}
      {connections.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : (
        TILES.map((t) => (
          <ConnectionCard
            key={t.kind}
            kind={t.kind}
            number={t.number}
            title={t.title}
            scopeNote={t.note}
            template={tpl(t.kind)}
            connection={pickConnection(list, t.kind)}
            dash={dashOf(t.kind)}
            role={role}
          >
            {t.kind === "LAND_REGISTER" && district ? <CoOwnerRefFetch districtId={district.id} /> : null}
          </ConnectionCard>
        ))
      )}

      {/* 05 */}
      <section aria-labelledby="tile-sync" className="rounded-lg border border-border bg-surface p-4 shadow-sm sm:p-5">
        <div className="flex items-start gap-3">
          <span aria-hidden="true" className="flex h-10 w-10 shrink-0 items-center justify-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
            05
          </span>
          <div>
            <h3 id="tile-sync" className="text-base font-semibold">
              05 구역 전체 동기화
            </h3>
            <p className="mt-1 text-sm text-muted-foreground">구역 필지는 공식 편입 필지 목록만 기준으로 합니다 — 주소·반경 검색으로 추가하지 않습니다.</p>
          </div>
        </div>

        {canAdmin ? (
          <div className="mt-4 space-y-2">
            <Button type="button" disabled={!canSync || syncBusy} aria-describedby={reasons.length > 0 ? reasonsId : undefined} onClick={runSync}>
              {syncBusy ? `동기화 진행 중… 최대 ${SYNC_MAX_MINUTES}분 소요` : "편입 필지 기준 동기화 실행"}
            </Button>
            <div className="space-y-1">
              <Button type="button" variant="outline" size="sm" disabled={!canFillNames} onClick={runFillNames}>
                건물명 채우기 (주소 API)
              </Button>
              <p className="text-xs text-muted-foreground">
                대장에 건물명이 없는 건축물만, 주소 API 결과의 건물관리번호가 정확히 같을 때만 채웁니다. 직접 입력한 이름은 바꾸지 않습니다.
              </p>
            </div>
            {syncBusy && (
              <p role="status" className="text-sm text-muted-foreground">
                공공데이터를 필지마다 조회하므로 최대 {SYNC_MAX_MINUTES}분 걸릴 수 있습니다. 다른 화면으로 이동해도 동기화는 계속되며, 이 화면으로
                돌아오면 결과를 볼 수 있습니다. 브라우저 창을 닫거나 새로고침하면 결과 보고서는 표시되지 않지만 서버의 동기화는 끝까지 실행되고
                연결 로그에 남습니다.
              </p>
            )}
            {testFailed && (
              <p className="text-sm font-medium text-consent-pending-text">연결 테스트가 실패한 연결이 있습니다. 동기화 전에 해당 연결을 확인하세요.</p>
            )}
            {reasons.length > 0 && (
              <ul id={reasonsId} className="list-disc pl-5 text-sm text-muted-foreground">
                {reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
          </div>
        ) : (
          <p className="mt-3 text-xs text-muted-foreground">동기화는 관리자만 실행할 수 있습니다.</p>
        )}

        <div aria-live="polite" className="mt-3 space-y-2">
          {syncError && (
            <p role="alert" className="text-sm font-medium text-danger">
              {syncError}
            </p>
          )}
          {report && <DistrictSyncReport report={report} />}
        </div>
      </section>

      {/* MOCK */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-semibold">시험용(MOCK) 연결 — 가상 데이터</h2>
            <p className="text-sm text-muted-foreground">인증키 없이 화면 흐름을 시험합니다. 만들어지는 데이터는 가상이며 주민 화면에 '시험 데이터'로 표시됩니다.</p>
          </div>
          {canCreateMock && mocks.length === 0 && (
            <Button type="button" variant="outline" disabled={mockBusy} onClick={addMock}>
              시험용(MOCK) 연결 추가
            </Button>
          )}
        </div>
        {mockError && (
          <p role="alert" className="text-sm font-medium text-danger">
            {mockError}
          </p>
        )}
        {mocks.map((c) => (
          <ConnectionCard
            key={c.id}
            kind="MOCK"
            title={`시험용(MOCK) 연결: ${c.service_name}`}
            scopeNote="실제 공공데이터가 아닙니다. 흐름 확인용입니다."
            connection={c}
            dash={dashOf("MOCK")}
            role={role}
          />
        ))}
      </div>
    </div>
  );
}
