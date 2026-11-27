/** 동/호 labels never double the suffix with real register values ('다동' + '2층302호'). */
import { describe, expect, it } from "vitest";
import { unitPlaceLabel, withSuffix } from "@/lib/units";

describe("unitPlaceLabel", () => {
  it.each([
    ["다동", "2층302호", "다동 2층302호"],
    ["1", "302", "1동 302호"],
    ["가", "101", "가동 101호"],
    ["가동", "302호", "가동 302호"],
    ["A동", "B01호", "A동 B01호"],
    ["101동", "2층 302호", "101동 2층 302호"],
    ["  다동 ", " 302 ", "다동 302호"],
    [null, "302호", "302호"],
    ["가", null, "가동"],
    [null, null, ""],
  ])("%s + %s -> %s", (dong, ho, label) => {
    expect(unitPlaceLabel(dong, ho)).toBe(label);
    expect(label).not.toMatch(/호호|동동/);
  });

  it("withSuffix", () => {
    expect(withSuffix("B01", "호")).toBe("B01호");
    expect(withSuffix("B01호", "호")).toBe("B01호");
    expect(withSuffix("  ", "호")).toBeNull();
  });
});
