"""
English translations for demo seed data.

These constants mirror the Russian ones in demo_seed.py and can be used
to populate the demo account when the UI language is English.
"""

# ── Confluence / setup definitions (English) ──────────────────────────────
CONFLUENCES_EN = [
    ("Order Block",              "#3b82f6", "Institutional order zone where smart money accumulated positions"),
    ("FVG (Fair Value Gap)",     "#8b5cf6", "Imbalance — unfilled price gap, magnet zone"),
    ("Break of Structure",       "#22c55e", "Structure break — trend change confirmation"),
    ("Key Level",                "#f59e0b", "Strong horizontal level: support or resistance"),
    ("Fibonacci 61.8%",          "#ef4444", "Retracement to 61.8% Fibonacci level — optimal entry zone"),
    ("Supply/Demand Zone",       "#f97316", "Accumulation or distribution area"),
    ("Liquidity Sweep",          "#06b6d4", "Stop hunt before reversal"),
    ("Trendline",                "#ec4899", "Dynamic support/resistance along the trendline"),
]

# ── Rule definitions (English) ─────────────────────────────────────────────
RULES_EN = [
    ("Stop loss is mandatory",           "#ef4444", "Never open a trade without a stop loss. Rule #1.", 0),
    ("Max 1% risk per trade",            "#f59e0b", "Position size must ensure stop loss won't exceed 1% of account.", 1),
    ("No trading after 2 losses",        "#f97316", "After two consecutive losses — break for at least 1 hour. No exceptions.", 2),
    ("Trade only with H1+ trend",        "#22c55e", "Trade direction must align with H1+ trend. Counter-trend only for A+ setups.", 3),
    ("Wait for entry confirmation",      "#3b82f6", "No anticipatory entries. Wait for candle pattern or BOS on LTF.", 4),
    ("No trading during news",           "#8b5cf6", "No new positions 30 min before and after major news (NFP, CPI, FOMC).", 5),
]

# ── Trade notes (English) ─────────────────────────────────────────────────
# List of 44 tuples (setup, notes) — one per trade in _TRADES order.
TRADE_NOTES_EN = [
    # 0: Clean breakout — great start (BUY WIN)
    ("Breakout",
     "Clean Asian range breakout during London. Entry after M5 BOS, stop behind OB. "
     "Waited for confirmation — no rush. Perfect execution, held to TP."),

    # 1: Early short — impatience (SELL LOSS)
    ("Reversal",
     "Rushed the short — didn't wait for confirmation. Engulfing candle hadn't closed yet, "
     "but I was already in. Lesson: patience."),

    # 2: EUR trend short (SELL WIN)
    ("Trend continuation",
     "Dollar strengthened after CPI. Waited for pullback after volatility and entered with "
     "the trend. Discipline."),

    # 3: Weekly support bounce (BUY WIN)
    ("Key level bounce",
     "Textbook bounce off weekly support. Order Block + FVG on H4 aligned. Triple confirmation "
     "= A+ class. Held all day, didn't touch — trusted the setup."),

    # 4: Counter-trend — bad idea (SELL LOSS)
    ("Counter-trend",
     "Went against the trend. H1 trend was bullish, but I tried catching a reversal on M15. "
     "Broke my rule. Deserved stop."),

    # 5: Double top — good short (SELL WIN)
    ("Reversal",
     "Double top on H1 with bearish engulfing. BOS confirmed — entered short. Liquidity sweep "
     "above the high before reversal."),

    # 6: EUR long without confirmation (BUY LOSS)
    ("Pullback",
     "Expected a bounce off the level, but it didn't hold. Trendline looked like support, "
     "but broke without reaction. Entry was early."),

    # 7: REVENGE TRADE — the most important lesson (SELL LOSS)
    ("Counter-trend",
     "REVENGE TRADE. After yesterday's loss I wanted to make it back — increased lot size, "
     "entered without a setup, broke ALL rules. Predictable result. This day made me rethink "
     "emotion management. Added rule: after 2 losses — stop for 1 hour."),

    # 8: S&P scalp from resistance (SELL WIN)
    ("Reversal",
     "Short from resistance after a fake breakout. Liquidity sweep above the level = short "
     "confirmation. Small profit."),

    # 9: Stopped by pips (BUY LOSS)
    ("Fibonacci",
     "Stopped out by literally 2 pips, then price went my way. Frustrating, but the stop was "
     "placed correctly. Won't move stops — discipline over one trade."),

    # 10: Fibo + OB — new month (BUY WIN)
    ("Fibonacci",
     "Entry at 61.8% of previous swing. OB at fib level + FVG — triple confirmation. "
     "Started March with A+ class. Monthly goal: 0 revenge trades."),

    # 11: Short from supply zone (SELL WIN)
    ("Reversal",
     "Bearish engulfing in H4 supply zone. All by checklist: BOS + liquidity sweep above "
     "the high."),

    # 12: BTC breakout (BUY WIN)
    ("Breakout",
     "BTC broke resistance with volume. Left overnight with reduced lot (learned from "
     "February's mistake). Closed in the morning."),

    # 13: EUR short on NFP (SELL WIN)
    ("Trend continuation",
     "Dollar strengthened on NFP. Waited for pullback AFTER the release, didn't trade during "
     "the news event. Rule 'no trading during news' = wait 30 minutes."),

    # 14: Early entry (BUY LOSS)
    ("Pullback",
     "Entered too early — didn't wait for zone reaction. Trendline and FVG aligned, but price "
     "didn't react. Wait for M5 BOS."),

    # 15: False breakout — trap (BUY LOSS)
    ("Breakout",
     "False breakout — got trapped. Entered on M15 without H1 confirmation. Large stop + large "
     "lot = big loss. Broke the 'wait for confirmation' rule. Painful, but memorable."),

    # 16: Patient short after pause (SELL WIN)
    ("Trend continuation",
     "After yesterday's loss — pause, analysis. Today entered only when EVERYTHING aligned: "
     "H1 BOS, OB, supply zone. Held position patiently all day. Monday's lesson learned."),

    # 17: S&P double bottom (BUY WIN)
    ("Key level bounce",
     "Double bottom + liquidity sweep below the low. Classic Wyckoff Spring pattern. "
     "Trendline aligned with the level."),

    # 18: Fibo + OB + FVG — triple (BUY WIN)
    ("Fibonacci",
     "Perfect entry at 61.8% fib + OB + FVG. Three layers of confirmation. R:R = 1:3. "
     "One of the best setups."),

    # 19: EUR before FOMC — mistake (BUY LOSS)
    ("Trend continuation",
     "Didn't account for FOMC positioning. Market was nervous, spreads widened. Broke the "
     "'no trading during news' rule. Must check economic calendar EVERY MORNING."),

    # 20: Counter-trend — short in bull trend (SELL LOSS)
    ("Counter-trend",
     "Tried to catch the top. H1 trend was bullish, but I shorted on M15. Trendline was "
     "providing support, but I somehow decided it would break."),

    # 21: Trendline bounce + OB (BUY WIN)
    ("Trend continuation",
     "Bounce off ascending trendline + H1 OB. Entry after M5 BOS. A+ setup — all by "
     "checklist. Noticed a pattern: my best trades = patience + confirmation + plan."),

    # 22: Scalp from zone (SELL WIN)
    ("Scalp",
     "Scalp from supply zone. Not a perfect setup, but price reacted from the level. "
     "Took quick profit, didn't get greedy."),

    # 23: S&P tight stop (BUY LOSS)
    ("Pullback",
     "Stop was too tight — got spiked out. Trendline was below, but I placed stop above "
     "it — mistake. Stop should be behind structure, not at fixed distance."),

    # 24: BEST TRADE OF THE MONTH (BUY WIN)
    ("Breakout",
     "BEST TRADE OF THE MONTH. Evening prep, level mapping, plan for three scenarios. "
     "Morning went according to plan A. Entry on breakout with confirmation, stop behind OB. "
     "Held ALL DAY without touching. Temptation to close at 2110 was huge, but I trusted "
     "my analysis. +$1850."),

    # 25: BTC short — double top (SELL WIN)
    ("Reversal",
     "Short from BTC double top. Supply zone aligned with the level. Closed before TP — "
     "didn't want to risk overnight."),

    # 26: Early short (SELL LOSS)
    ("Reversal",
     "Early short again — supply zone didn't work. Need more patience. Pattern was there "
     "but without LTF BOS."),

    # 27: Breakout with follow-through (BUY WIN)
    ("Breakout",
     "London breakout with strong follow-through. Entry after BOS, stop behind structure. "
     "Good week close."),

    # 28: EUR short (SELL WIN)
    ("Trend continuation",
     "Dollar strengthening — all with the trend. Clean pullback entry, closed before "
     "session end."),

    # 29: Short from resistance (SELL WIN)
    ("Reversal",
     "Reversal from key resistance. OB + bearish engulfing = confirmed short. "
     "Closed at TP."),

    # 30: False bounce (BUY LOSS)
    ("Key level bounce",
     "Expected bounce from trendline and key level, but price broke down. Two indicators "
     "gave false signal."),

    # 31: End-of-month impatience (SELL LOSS)
    ("Counter-trend",
     "Last day of month — wanted to close in profit. Entered short against the trend. "
     "Broke H1+ rule. Month still in profit, but ruined the mood."),

    # 32: New month — strong long (BUY WIN)
    ("Trend continuation",
     "New month, fresh mindset. Trend continuation after H1 BOS. Stop behind structure."),

    # 33: EUR trend short (SELL WIN)
    ("Trend continuation",
     "EUR weakening, key level broken. Clean pullback entry. Two winners in one day."),

    # 34: Short from supply zone (SELL WIN)
    ("Reversal",
     "Supply zone + liquidity sweep + FVG. Triple confirmation for short. R:R = 1:3. "
     "Perfect execution."),

    # 35: BTC swing from fib 61.8% (BUY WIN) — open Fri, close Mon
    ("Fibonacci",
     "Swing from fib 61.8% — OB + FVG aligned with the level. "
     "Reduced lot for the weekend. Closed Monday morning near 0.382."),

    # 36: Early long (BUY LOSS)
    ("Pullback",
     "Entry on pullback to OB, but without confirmation. Trendline was below, but price "
     "didn't reach it. Working loss."),

    # 37: S&P short from resistance (SELL WIN)
    ("Reversal",
     "Short from resistance — fake breakout up with pullback. Liquidity sweep confirmed "
     "the reversal."),

    # 38: OB + FVG + fibo — perfect entry (BUY WIN)
    ("Fibonacci",
     "OB + FVG + 61.8% fib — triple alignment. Best April setup. Held all day without "
     "doubt."),

    # 39: Spiked out (SELL LOSS)
    ("Scalp",
     "Spike took out the stop. Idea was right — price reversed afterward. But stop behind "
     "trendline was too tight. Accept it. Not every setup works out."),

    # 40: EUR fib long (BUY WIN)
    ("Fibonacci",
     "Pullback to fib 61.8% — aligned with former resistance. Confident entry, "
     "closed before session end."),

    # 41: Trend short (SELL WIN)
    ("Trend continuation",
     "Short with H1 downtrend. BOS confirmed — entered and held. Clean execution."),

    # 42: Open gold long
    ("Trend continuation",
     "Trend continuation entry. OB + trendline. Holding — plan unchanged."),

    # 43: Open EUR short
    ("Trend continuation",
     "Dollar strengthening. Waiting for FOMC next week — if all goes to plan, "
     "target 1.1520."),
]

# ── Daily journal entries (English) ────────────────────────────────────────
# List of 18 tuples (date, mood, content) — same dates and moods as Russian.
JOURNALS_EN = [
    # -- February 2026 --
    ("2026-02-03", 5,
     "<h2>Day one — great start</h2>"
     "<p>Started keeping a journal today. First trade — Asian range breakout on gold. "
     "Everything went according to plan: waited for confirmation, entered, held to TP.</p>"
     "<p>Feeling great. The systematic approach is starting to work. "
     "Key — don't get complacent after a good day.</p>"
     "<p><strong>Lesson of the day:</strong> Evening prep = morning calm.</p>"),

    ("2026-02-12", 1,
     "<h2>Worst day. Turning point.</h2>"
     "<p>Yesterday's EUR loss triggered the urge to 'make it back.' "
     "Result — REVENGE TRADE. Increased lot, entered without a setup, "
     "on pure emotion. Outcome: -$1050 on a single trade.</p>"
     "<p>Analyzing what happened:</p>"
     "<ol><li>Loss triggered the urge to 'recover'</li>"
     "<li>Increased risk (broke the 1% rule)</li>"
     "<li>Entered without confirmation</li>"
     "<li>Traded against the trend</li></ol>"
     "<p><strong>Decision:</strong> Adding a rule — after 2 consecutive losses, "
     "break for 1 hour. No exceptions.</p>"
     "<p>A painful lesson, but necessary.</p>"),

    ("2026-02-28", 4,
     "<h2>February review</h2>"
     "<p>First full month with a journal. Results:</p>"
     "<ul><li>Total trades: 10</li>"
     "<li>WR: 50% — room to grow</li>"
     "<li>Best trade: +$1,620 (Feb 3, breakout)</li>"
     "<li>Worst trade: -$1,050 (Feb 12, revenge)</li>"
     "<li>Violation patterns: impatience, counter-trend, revenge</li></ul>"
     "<p><strong>Key lessons:</strong></p>"
     "<ol><li>Revenge trading — my enemy #1</li>"
     "<li>Best trades = preparation + confirmation</li>"
     "<li>Shorts work just as well when with the trend</li></ol>"
     "<p>March goal: 0 revenge trades, WR > 60%.</p>"),

    # -- March 2026 --
    ("2026-03-02", 4,
     "<p>Good start to the month. Entry at 61.8% fib + OB — clean setup. +$1540. "
     "March goal on my mind: 0 revenge trades.</p>"
     "<p>Checked all rules before entry — checklist 100% complete.</p>"),

    ("2026-03-05", 4,
     "<p>Good day — EUR short on NFP. Waited 30 minutes after the release. "
     "'No trading during news' rule helped — entered when volatility settled.</p>"
     "<p>BTC overnight also closed in profit. Reduced lot — learned from "
     "February's mistake.</p>"),

    ("2026-03-09", 2,
     "<p>False breakout — got trapped. -$1270. Painful.</p>"
     "<p>Analysis: entered on M15 without H1 confirmation. Broke the "
     "'wait for confirmation' rule.</p>"
     "<p>But! Didn't try to revenge trade. Closed the terminal. "
     "Didn't break the 2-loss rule.</p>"
     "<p><strong>Progress:</strong> In February I would've jumped into a revenge trade "
     "after a loss like this. Today I stopped. That's growth.</p>"),

    ("2026-03-10", 4,
     "<p>Yesterday's analysis helped. Today entered only when EVERYTHING aligned: "
     "BOS on H1, OB, supply zone. Result: +$670.</p>"
     "<p>Pattern: after loss → pause → analysis → quality entry next day.</p>"),

    ("2026-03-13", 2,
     "<p>Entered EUR before FOMC — didn't check the calendar! "
     "Broke my own rule. Spreads widened, got stopped out.</p>"
     "<p><strong>Action:</strong> Added a reminder — check economic calendar "
     "every morning before trading.</p>"),

    ("2026-03-17", 5,
     "<h2>Checklist = results</h2>"
     "<p>Before entry today, went through all 6 rules:</p>"
     "<ol><li>Stop loss set</li>"
     "<li>Risk < 1%</li>"
     "<li>No loss streak</li>"
     "<li>H1 trend aligns</li>"
     "<li>Confirmation present (M5 BOS)</li>"
     "<li>No major news</li></ol>"
     "<p>Result: A+ trade, +$885. Trendline bounce + H1 OB.</p>"
     "<p><strong>Takeaway:</strong> The checklist is a filter that eliminates bad trades. "
     "When all 6 points are green — entry is almost always profitable.</p>"),

    ("2026-03-20", 5,
     "<h2>Best trade of the month!</h2>"
     "<p>+$1850 on a single trade. Evening prep, plan for 3 scenarios, "
     "morning went according to plan A.</p>"
     "<p>Main achievement — held the position ALL DAY. Temptation to close at 2110 "
     "was huge, but I stayed. And price reached TP.</p>"
     "<p>This day showed I can:</p>"
     "<ul><li>Prepare in advance</li>"
     "<li>Trust my analysis</li>"
     "<li>Control greed and fear</li>"
     "<li>Hold positions by plan</li></ul>"),

    ("2026-03-25", 4,
     "<p>Good London breakout. +$1216. Week close in profit.</p>"
     "<p>Stats: out of last 10 trades, 7 in profit. All 7 — with full checklist. "
     "All 3 losers — without entry confirmation.</p>"
     "<p>Correlation is obvious. Checklist works.</p>"),

    ("2026-03-31", 3,
     "<h2>March review</h2>"
     "<p>Monthly results:</p>"
     "<ul><li><strong>0 revenge trades</strong> — goal achieved!</li>"
     "<li>22 trades, WR ~64%</li>"
     "<li>Shorts improved — learned to wait for confirmation</li>"
     "<li>Worst day: March 9 (-$1270), but no revenge</li>"
     "<li>Broke 'no trading during news' rule once (FOMC)</li></ul>"
     "<p><strong>Evolution:</strong></p>"
     "<p>February: impulsive entries, revenge, 50% WR.</p>"
     "<p>March: discipline, checklist, 64% WR.</p>"
     "<p>The journal genuinely helps. When you write down mistakes — "
     "they stop repeating.</p>"
     "<p>April: goal — WR > 70%, trade only A and A+ setups.</p>"),

    # -- April 2026 --
    ("2026-04-01", 5,
     "<h2>Strong April start</h2>"
     "<p>Two entries — two winners. Gold +$1144 (long from demand zone), EUR +$280 (trend short).</p>"
     "<p>Screenshot — XAUUSD long: price came into the demand zone at 4002, bounced and ran to 4017. "
     "Stop behind structure, entry after BOS. Clean execution.</p>"
     '<img src="/uploads/journal/demo_apr01.png" alt="XAUUSD long from demand zone" data-width="50%" data-align="center" style="max-width:100%;border-radius:8px;margin:12px 0"/>'
     "<p>Noticing: when I don't chase quantity and take only the best setups — "
     "results are consistently good.</p>"),

    ("2026-04-02", 5,
     "<p>XAUUSD short from supply zone — class A+, +$725.</p>"
     "<p>Triple confirmation: supply zone + liquidity sweep above the high + FVG. "
     "Entry at 4054, price ran to 4040. R:R = 1:3.</p>"
     '<img src="/uploads/journal/demo_apr02.png" alt="XAUUSD short from supply zone" data-width="50%" data-align="center" style="max-width:100%;border-radius:8px;margin:12px 0"/>'
     "<p>Shorts now work as well as longs. In February I was shorting on luck, "
     "now — by system. Progress is visible.</p>"),

    ("2026-04-06", 4,
     "<p>Monday — three trades closed: gold A+ long (+$1504), S&P short (+$96), "
     "BTC swing from Friday (+$375).</p>"
     "<p>Screenshot — BTC entry from fib 61.8% ($85,980). OB + FVG aligned with the level. "
     "Opened Friday, held over the weekend, closed Monday morning near 0.382.</p>"
     '<img src="/uploads/journal/demo_apr04.png" alt="BTCUSDT Fibonacci entry at 0.618" data-width="50%" data-align="center" style="max-width:100%;border-radius:8px;margin:12px 0"/>'
     "<p>Noticed: OB + FVG + fib 61.8% = my best setup. When all three align — "
     "win rate is nearly 100%. Recording as a template for all instruments.</p>"),

    ("2026-04-07", 4,
     "<h2>Tuesday — three entries, two winners</h2>"
     "<p>Gold trend short +$685, EUR fib long +$380. One spike stop (-$255).</p>"
     "<p>Screenshot — EUR long from fib 61.8% (1.1510). Pullback to former resistance aligned "
     "with the Fibonacci level. Confident entry, closed before NY close.</p>"
     '<img src="/uploads/journal/demo_apr07.png" alt="EURUSD Fibonacci long entry" data-width="50%" data-align="center" style="max-width:100%;border-radius:8px;margin:12px 0"/>'
     "<p>Gold stop doesn't bother me — trendline gave a tight stop, it happens. "
     "Two out of three in profit — normal working day.</p>"
     "<p>April is going strong so far: 10 trades, 8 in profit (80% WR). "
     "Key — keep trading the system and don't get complacent.</p>"),
]
