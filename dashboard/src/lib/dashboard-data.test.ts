import { expect, spyOn, test } from "bun:test";
import { ComparisonTable } from "../components/comparison-table";
import { asNumber, loadDashboardData } from "./dashboard-data";

const expected = {
  option1: [-10, -6, -4, 0],
  option5: [6, 7, -1, 0],
  option6: [6, 7, -1, 0],
  option7: [-10, 4, 3, -17],
  option12: [6, 7, -1, 0],
  option13: [-10, 4, 3, -17],
  option14: [-10, 4, 3, -17],
  balanced_fix: [-10, 4, 3, -17],
  reverse_roth: [-10, -13, 3, 0],
};

const results = [
  "year,reform_name,scoring_type,baseline_revenue,reform_revenue,revenue_impact,baseline_tob_oasdi,baseline_tob_medicare_hi,tob_oasdi_impact,tob_medicare_hi_impact,oasdi_net_impact,hi_net_impact",
  ...Object.keys(expected).map((name) =>
    [2040, name, "static", 10, 0, -10, 60, 40, 4, 3, 7, -1].join(","),
  ),
  "2041,option1,static,10,0,-10,0,0,4,3,7,-1",
  "2042,option1,static,10,0,-10,-41,40,4,3,7,-1",
  "2040,option1,behavioral,10,0,12bad,60,40,4,3,7,-1",
].join("\n");

test("baseline shares, statutory splits and nonpositive baselines", async () => {
  const request = spyOn(globalThis, "fetch").mockImplementation(
    Object.assign(
      async (path: RequestInfo | URL) =>
        new Response(String(path).endsWith("/results.csv") ? results : ""),
      { preconnect: fetch.preconnect },
    ),
  );
  try {
    const data = await loadDashboardData("static");
    expect(data.option1).toHaveLength(3);
    for (const [name, split] of Object.entries(expected)) {
      const [row] = data[name];
      expect(row.reformRevenue).toBe(0);
      expect([
        row.revenueImpact,
        row.tobOasdiImpact,
        row.tobMedicareHiImpact,
        row.generalFundImpact,
      ]).toEqual(split);
    }
    for (const row of data.option1.slice(1)) {
      expect([row.revenueImpact, row.tobOasdiImpact, row.tobMedicareHiImpact])
        .toEqual([-10, 0, 0]);
    }
    const statutory = await loadDashboardData("static", "currentLaw");
    expect(statutory.option1[0].tobOasdiImpact).toBe(4);
    expect(statutory.reverse_roth[0].tobOasdiImpact).toBe(-13);
    expect(await loadDashboardData("static", "baselineShares", "ssSolvent"))
      .toEqual({});
    await expect(loadDashboardData("behavioral", "baselineShares"))
      .rejects.toThrow(/12bad/);
  } finally {
    request.mockRestore();
  }
});

test("comparison table is absent without external estimates", () => {
  expect(ComparisonTable({
    reformId: "unknown",
    policyEngineEstimate: 0,
    scoringType: "static",
  })).toBeNull();
});

test("required numeric cells distinguish zero from invalid data", () => {
  expect(asNumber(0)).toBe(0);
  expect(asNumber(" 0 ")).toBe(0);
  expect(asNumber("-1.25e2")).toBe(-125);
  for (const value of [undefined, null, "", " ", "bad", "12bad", "1e999", NaN]) {
    expect(() => asNumber(value)).toThrow(/Invalid required numeric value/);
  }
});
