/** (P) Owner de-duplication in 소유자 지정: the registered-owner path comes first; a typed new name that
 * matches an existing owner (normalised) asks "같은 사람인가요?" before anything is created. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AssignOwnerDialog } from "@/components/admin/AssignOwnerDialog";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

function open(sameName: { id: string; display_name: string }[]) {
  const done = vi.fn();
  const api = stubFetch("ADMIN", (c) => {
    if (c.path === "/api/admin/people/owners" && c.method === "GET") {
      const p = new URL(c.url, "http://x").searchParams;
      if (p.get("same_name")) return json({ items: sameName.map((o) => ({ ...o, kind: "PRIVATE" })), total: sameName.length });
      return json({ items: [], total: 0 });
    }
    if (c.path === "/api/admin/people/owners" && c.method === "POST") return json({ id: "new1", kind: "PRIVATE", display_name: "김 철수" }, 201);
    if (c.path === "/api/admin/people/ownerships") return json({ id: "w1" }, 201);
    return undefined;
  });
  renderWithClient(<AssignOwnerDialog label="101호" assetType="UNIT" assetId="u1" showContact={false} onClose={() => {}} onDone={done} />);
  return { api, done, dialog: screen.getByRole("dialog", { name: "소유자 지정 — 101호" }) };
}

async function typeNew(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement, name: string) {
  await user.click(within(dialog).getByRole("radio", { name: "새 소유자 등록" }));
  await user.type(within(dialog).getByLabelText(/소유자 이름/), name);
  await user.click(within(dialog).getByRole("radio", { name: /미검증/ }));
  await user.click(within(dialog).getByRole("button", { name: "지정" }));
}

describe("(P) 소유자 지정 de-duplication", () => {
  it("'이미 등록된 소유자 선택' is the first, selected path with a name search", () => {
    const { dialog } = open([]);
    const radios = within(dialog).getAllByRole("radio");
    expect(radios[0]).toHaveAccessibleName(/이미 등록된 소유자 선택/);
    expect(radios[0]).toBeChecked();
    expect(within(dialog).getByLabelText("소유자 검색")).toHaveAttribute("placeholder", "이름으로 검색");
  });

  it("a matching name asks first; '기존 소유자 사용' assigns the existing owner and creates nobody", async () => {
    const user = userEvent.setup();
    const { api, dialog } = open([{ id: "o1", display_name: "김철수" }]);
    await typeNew(user, dialog, "김 철수");
    const prompt = await within(dialog).findByTestId("same-owner-prompt");
    expect(prompt).toHaveTextContent("같은 사람인가요?");
    expect(api.of("GET", /\/owners$/).at(-1)!.url).toContain("same_name=" + encodeURIComponent("김 철수").replace(/%20/g, "+"));
    expect(api.of("POST", /\/owners$/)).toHaveLength(0);
    await user.click(within(prompt).getByRole("button", { name: "기존 소유자 사용" }));
    expect(within(dialog).getAllByRole("radio")[0]).toBeChecked();
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(api.of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(api.of("POST", /\/ownerships$/)[0]!.body).toMatchObject({ owner_id: "o1" });
    expect(api.of("POST", /\/owners$/)).toHaveLength(0);
  });

  it("'다른 사람입니다' registers the new owner on the next 지정", async () => {
    const user = userEvent.setup();
    const { api, dialog } = open([{ id: "o1", display_name: "김철수" }]);
    await typeNew(user, dialog, "김 철수");
    await user.click(await within(dialog).findByRole("button", { name: "다른 사람입니다" }));
    expect(within(dialog).queryByTestId("same-owner-prompt")).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(api.of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(api.of("POST", /\/owners$/)[0]!.body).toEqual({ kind: "PRIVATE", display_name: "김 철수" });
    expect(api.of("POST", /\/ownerships$/)[0]!.body).toMatchObject({ owner_id: "new1" });
  });

  it("no match: registers straight away", async () => {
    const user = userEvent.setup();
    const { api, dialog } = open([]);
    await typeNew(user, dialog, "박영희");
    await waitFor(() => expect(api.of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(within(dialog).queryByTestId("same-owner-prompt")).toBeNull();
  });
});
