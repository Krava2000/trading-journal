// frontend/__tests__/verdict.test.ts
import { computeVerdict, MIN_SAMPLE } from "@/lib/verdict";
import type { Analytics, EmotionStat, SessionStat, DisciplineStats, RuleStat, TradeGrade } from "@/lib/types";

const emo = (emotion: string, total_pnl: number, count: number, win_rate = 50): EmotionStat =>
  ({ emotion, total_pnl, count, wins: Math.round((win_rate / 100) * count), win_rate, avg_pnl: total_pnl / count });

const emptyDisc = (): DisciplineStats =>
  ({ by_rule: [], by_emotion: [], by_entry_quality: [], by_session: [] });

const build = (over: Partial<Pick<Analytics, "discipline" | "trade_grades">>): Pick<Analytics, "discipline" | "trade_grades"> =>
  ({ discipline: emptyDisc(), trade_grades: [], ...over });

describe("computeVerdict", () => {
  it("returns no hero when there is no data", () => {
    expect(computeVerdict(null).hero).toBeNull();
    expect(computeVerdict(build({})).hero).toBeNull();
  });

  it("ignores emotion candidates below the sample gate", () => {
    const a = build({ discipline: { ...emptyDisc(),
      by_emotion: [emo("calm", 9999, MIN_SAMPLE - 1)] } });
    expect(computeVerdict(a).hero).toBeNull();
  });

  it("builds an emotion contrast candidate from best vs worst qualifying emotion", () => {
    const a = build({ discipline: { ...emptyDisc(),
      by_emotion: [emo("calm", 8400, 24, 70), emo("frustrated", -2100, 6, 30)] } });
    const { hero } = computeVerdict(a);
    expect(hero?.dim).toBe("emotion");
    expect(hero?.best.label).toBe("calm");
    expect(hero?.best.pnl).toBe(8400);
    expect(hero?.worst?.label).toBe("frustrated");
    expect(hero?.worst?.pnl).toBe(-2100);
    expect(hero?.impact).toBe(8400 + 2100);
  });

  it("builds a rule candidate as followed vs broken swing", () => {
    const rules: RuleStat[] = [
      { rule_id: 1, rule_name: "No trading news", rule_color: "#fff",
        followed: { count: 40, wins: 25, win_rate: 62, pnl: 5000, avg_pnl: 125 },
        broken:   { count: 12, wins: 4,  win_rate: 33, pnl: -3100, avg_pnl: -258 } },
    ];
    const a = build({ discipline: { ...emptyDisc(), by_rule: rules } });
    const { hero } = computeVerdict(a);
    expect(hero?.dim).toBe("rule");
    expect(hero?.best.label).toBe("No trading news");
    expect(hero?.best.pnl).toBe(5000);
    expect(hero?.worst?.pnl).toBe(-3100);
    expect(hero?.impact).toBe(5000 - (-3100)); // swing = 8100
  });

  it("adds the top A+ setup as a single (no worst) candidate", () => {
    const grades: TradeGrade[] = [
      { combo: "OB + FVG", count: 18, wins: 13, losses: 5, win_rate: 72, total_pnl: 6200, avg_pnl: 344, profit_factor: 3.1, grade: "A+" },
      { combo: "MA cross", count: 9, wins: 3, losses: 6, win_rate: 33, total_pnl: -400, avg_pnl: -44, profit_factor: 0.6, grade: "C" },
    ];
    const a = build({ trade_grades: grades });
    const { chips } = computeVerdict(a);
    const setup = chips.find((c) => c.dim === "setup");
    expect(setup?.best.label).toBe("OB + FVG");
    expect(setup?.worst).toBeNull();
    expect(setup?.impact).toBe(6200);
  });

  it("picks the highest-total_pnl A+ setup when several A+ setups exist", () => {
    const grades: TradeGrade[] = [
      { combo: "OB + FVG", count: 18, wins: 13, losses: 5, win_rate: 72, total_pnl: 6200, avg_pnl: 344, profit_factor: 3.1, grade: "A+" },
      { combo: "BOS + OB", count: 22, wins: 16, losses: 6, win_rate: 73, total_pnl: 9000, avg_pnl: 409, profit_factor: 3.4, grade: "A+" },
    ];
    const a = build({ trade_grades: grades });
    const setup = computeVerdict(a).chips.find((c) => c.dim === "setup");
    expect(setup?.best.label).toBe("BOS + OB");
    expect(setup?.best.pnl).toBe(9000);
  });

  it("does not surface a lone all-negative dimension as a positive 'best' claim", () => {
    const a = build({ discipline: { ...emptyDisc(), by_emotion: [emo("frustrated", -50, 8, 30)] } });
    const { hero, chips } = computeVerdict(a);
    expect(chips.some((c) => c.dim === "emotion")).toBe(false);
    expect(hero).toBeNull();
  });

  it("ranks the largest-impact dim first and dedupes to one chip per dim, max 3", () => {
    const rules: RuleStat[] = [
      { rule_id: 1, rule_name: "R", rule_color: "#fff",
        followed: { count: 40, wins: 25, win_rate: 62, pnl: 5000, avg_pnl: 125 },
        broken:   { count: 12, wins: 4, win_rate: 33, pnl: -3100, avg_pnl: -258 } },
    ];
    const sessions: SessionStat[] = [
      { session: "morning", total_pnl: 900, count: 30, wins: 18, win_rate: 60, avg_pnl: 30 },
      { session: "night", total_pnl: -600, count: 8, wins: 2, win_rate: 25, avg_pnl: -75 },
    ];
    const grades: TradeGrade[] = [
      { combo: "OB + FVG", count: 18, wins: 13, losses: 5, win_rate: 72, total_pnl: 6200, avg_pnl: 344, profit_factor: 3.1, grade: "A+" },
    ];
    const a = build({
      discipline: { ...emptyDisc(), by_rule: rules,
        by_emotion: [emo("calm", 8400, 24, 70), emo("frustrated", -2100, 6, 30)],
        by_session: sessions },
      trade_grades: grades,
    });
    const { hero, chips } = computeVerdict(a);
    expect(hero?.dim).toBe("emotion"); // impact 10500 > rule 8100 > setup 6200 > session 1500
    expect(chips).toHaveLength(3);
    expect(chips.map((c) => c.dim)).toEqual(["emotion", "rule", "setup"]);
    expect(new Set(chips.map((c) => c.dim)).size).toBe(3); // no dim repeats
  });
});
