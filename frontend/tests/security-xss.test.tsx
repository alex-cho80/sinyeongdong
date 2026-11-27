import { screen, waitFor } from "@testing-library/react";
import fs from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BuildingsView } from "@/components/admin/BuildingsView";
import { ConsentsView } from "@/components/admin/ConsentsView";
import { OwnersView } from "@/components/admin/OwnersView";
import { ParcelsView } from "@/components/admin/ParcelsView";
import { SettingsView } from "@/components/admin/SettingsView";
import { setCsrfToken } from "@/lib/api";
import { isHttpUrl } from "@/lib/settings";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";
import { unitOf } from "./consent-fixture";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => {
  setCsrfToken(null);
  (window as unknown as Record<string, unknown>).__xss = 0;
});
afterEach(() => vi.unstubAllGlobals());

/** Hostile strings a malicious data source / editor could store in any text column. */
const X = {
  script: "<script>window.__xss=1</script>",
  img: '"><img src=x onerror="window.__xss=2">',
  svg: "<svg/onload=window.__xss=3>",
  attr: "' autofocus onfocus='window.__xss=4",
  iframe: "<iframe src=javascript:window.__xss=5></iframe>",
  js: "javascript:window.__xss=6",
};

/** Nothing the payload describes may exist as an element/attribute in the DOM. */
function expectInert() {
  const html = document.body.innerHTML;
  expect(document.querySelectorAll("script, iframe, svg[onload], img[onerror], img[src='x']")).toHaveLength(0);
  const withHandlers = [...document.body.querySelectorAll("*")].filter((el) =>
    [...el.attributes].some((a) => a.name.startsWith("on")),
  );
  expect(withHandlers).toHaveLength(0);
  expect(document.querySelectorAll("a[href^='javascript:' i]")).toHaveLength(0);
  expect((window as unknown as Record<string, unknown>).__xss).toBe(0);
  // the payload is present only as escaped text
  expect(html).not.toMatch(/<script/i);
  expect(html).not.toMatch(/<img[^>]*onerror/i);
}

const consentRow = {
  voter_id: "v-x", jibun: X.script, building_name: X.img, housing_type: "MULTI_UNIT", dong: X.svg, ho: X.attr,
  owner_display_name: X.img, excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN",
  document_submitted: false, document_verified: false, confirmed_on: null, agreed_on: null, method: X.iframe,
  note: X.script, joint_agree_count: null, joint_total_count: null, updated_by: X.svg, updated_at: null, version: 1,
};

describe("stored XSS payloads render as text, never as markup", () => {
  it("consent table (owner, building, address, unit, note)", async () => {
    stubFetch("ADMIN", (c) => {
      // (0012) the payloads sit on the unit row and on its one member (the owner's own consent)
      if (c.path === "/api/admin/consents") return json({ items: [unitOf(consentRow, "o-x")], total: 1 });
      if (c.path === "/api/admin/consents/superseded") return json({ items: [], total: 0 });
      if (c.path === "/api/admin/dashboard") return json({ latest_snapshot: null });
      if (c.path.startsWith("/api/admin/assets/")) return json({ items: [], total: 0 });
      return undefined;
    });
    renderWithClient(<ConsentsView />);
    expect((await screen.findAllByText(X.img, { exact: true })).length).toBeGreaterThan(0);
    // the aria-label built from the owner name is an attribute: quotes must not break out of it
    expect(screen.getAllByRole("combobox", { name: new RegExp(X.img.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) }).length).toBe(1);
    expectInert();
  });

  it("owner register (name, whereabouts note)", async () => {
    stubFetch("ADMIN", (c) =>
      c.path === "/api/admin/people/owners"
        ? json({
            items: [{ id: "o1", kind: "PRIVATE", agency_id: X.svg, display_name: X.script, rrn_absent_in_register: false,
              address_mismatch: false, whereabouts_unknown: true, whereabouts_note: X.img, source: "MANUAL", contact: X.iframe }],
            total: 1,
          })
        : undefined,
    );
    renderWithClient(<OwnersView />);
    expect((await screen.findAllByText(X.script, { exact: false })).length).toBeGreaterThan(0);
    expectInert();
  });

  it("parcels and buildings tables", async () => {
    stubFetch("DATA_ENTRY", (c) => {
      if (c.path === "/api/admin/assets/parcels")
        return json({ items: [{ id: "p1", pnu: "1168010100100010000", address: X.script, jimok: X.img, area_m2: "1.00", source: "MANUAL" }], total: 1 });
      if (c.path === "/api/admin/assets/buildings")
        return json({ items: [{ id: "b1", register_id: X.svg, mgmt_bld_no: X.attr, name: X.img, main_use_name: X.script, etc_use_text: X.iframe,
          floors: 1, total_floor_area_m2: "1.00", household_count: 1, dwelling_count: 1, name_hint_villa: false, housing_type: "UNCLASSIFIED", parcel_ids: [], source: "MANUAL" }], total: 1 });
      return undefined;
    });
    const a = renderWithClient(<ParcelsView />);
    expect((await screen.findAllByText(X.script, { exact: false })).length).toBeGreaterThan(0);
    expectInert();
    a.unmount();
    renderWithClient(<BuildingsView />);
    expect((await screen.findAllByText(X.img, { exact: false })).length).toBeGreaterThan(0);
    expectInert();
  });

  it("policy law references: only http(s) URLs become links", async () => {
    stubFetch("SUPER_ADMIN", (c) => {
      if (c.path === "/api/admin/policies")
        return json({
          active: { version: 0, approved: false, provisional: true, target_ratio: null, target_op: "GTE", joint_rep_threshold: { num: 3, den: 4 }, area_requirement_applies: false },
          items: [{ id: "p1", version: 1, approved: false, approved_by_email: null, approved_at: null, target_ratio: "0.5", target_op: "GT",
            joint_rep_threshold: "0.75", area_requirement_applies: false, created_at: "2026-11-26T00:00:00Z",
            law_refs: [{ law: "악성법", article: null, note: X.img, url: X.js }, { law: "정상법", article: null, note: null, url: "https://example.org/law" }] }],
        });
      if (c.path === "/api/super/users") return json({ items: [], total: 0 });
      return undefined;
    });
    renderWithClient(<SettingsView />);
    await screen.findByText(/악성법/);
    await waitFor(() => expect(screen.getByText(/정상법/)).toBeInTheDocument());
    expectInert();
    const links = [...document.querySelectorAll("a[href^='http']")];
    expect(links.every((a) => a.getAttribute("rel")?.includes("noopener"))).toBe(true);
  });

  it("isHttpUrl rejects script-capable schemes", () => {
    for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "data:text/html,<script>1</script>",
      "vbscript:x", "file:///etc/passwd", "//evil.example", "/relative", "ftp://x", ""]) {
      expect(isHttpUrl(bad), bad).toBe(false);
    }
    expect(isHttpUrl("https://example.org/a?b=1")).toBe(true);
    expect(isHttpUrl("http://example.org")).toBe(true);
  });
});

// ---------------------------------------------------------------- static guarantees
const ROOT = path.resolve(__dirname, "..");
const SRC_DIRS = ["app", "components", "lib"];

/** Comments may legitimately mention a sink ("never uses localStorage"); code may not. */
function stripComments(t: string): string {
  return t.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
}

function sources(): { file: string; text: string }[] {
  const out: { file: string; text: string }[] = [];
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.(tsx?|jsx?|mjs)$/.test(e.name)) out.push({ file: path.relative(ROOT, p), text: stripComments(fs.readFileSync(p, "utf8")) });
    }
  };
  for (const d of SRC_DIRS) walk(path.join(ROOT, d));
  return out;
}

describe("frontend source has no HTML-injection sinks", () => {
  const SINKS: [string, RegExp][] = [
    ["dangerouslySetInnerHTML", /dangerouslySetInnerHTML/],
    ["innerHTML", /\.innerHTML\b/],
    ["outerHTML", /\.outerHTML\b/],
    ["insertAdjacentHTML", /insertAdjacentHTML/],
    ["document.write", /document\.write(ln)?\s*\(/],
    ["eval", /(^|[^.\w])eval\s*\(/],
    ["new Function", /new\s+Function\s*\(/],
    ["setTimeout(string)", /set(Timeout|Interval)\s*\(\s*["'`]/],
    ["javascript: literal", /["'`]javascript:/i],
    ["window.open", /window\.open\s*\(/],
    ["document.cookie", /document\.cookie/],
    ["localStorage/sessionStorage use", /\b(localStorage|sessionStorage)\s*[.[]/],
  ];
  const files = sources();

  it("scanned a meaningful number of files", () => {
    expect(files.length).toBeGreaterThan(60);
  });

  it.each(SINKS)("no %s", (_name, re) => {
    const hits = files.filter((f) => re.test(f.text)).map((f) => f.file);
    expect(hits).toEqual([]);
  });

  it("every target=_blank link has rel=noopener", () => {
    const bad = files.filter((f) => /target=["']_blank["']/.test(f.text) && !/rel=["'][^"']*noopener/.test(f.text));
    expect(bad.map((f) => f.file)).toEqual([]);
  });

  it("the scanner finds a planted sink (not vacuous)", () => {
    const planted = "el.innerHTML = userInput; <div dangerouslySetInnerHTML={{__html: x}} />";
    expect(SINKS.filter(([, re]) => re.test(planted)).length).toBeGreaterThanOrEqual(2);
  });
});
