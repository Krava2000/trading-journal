"""
Label the imported 42 trades from mt5_history_2026_profitable.xlsx for the
"profitable trader" video demo.

Usage:
    python -m scripts.label_profitable_account --username VladGG

Run AFTER importing mt5_history_2026_profitable.xlsx via the UI. The script
auto-detects the right account by looking for trades whose MT5 ticket IDs
fall in the range the generator assigns (205891701..205891742) — so it can't
touch the losing-trader account (whose tickets start at 178350001) or any
other account the user has.

Pass --account-id as an override if the auto-detect can't decide (e.g. the
user imported the same XLSX into two accounts).

Adds: confluences (8 shared), rules (6 shared), per-trade labels (emotion,
classification, setup string, notes, timeframe, entry_quality, exit_reason,
market_context, session), Trade↔Confluence links, Trade↔Rule checks, and
Russian diary entries.

Design intent — what the AI will pick up:
  - Снятие ликвидности is the dominant setup (~22 trades, ~82% WR, top P&L)
  - Order Block / FVG are close seconds — multi-confluence A+ setups win big
  - Counter-trend setups (Трендовая линия, Зона предложения) underperform
  - Rule "Торговать только по тренду H1+": followed→73% WR, broken→37%
  - Rule "Ждать подтверждение входа": followed→high WR, broken→low
  - Emotion: confident/focused/patient on wins; impatient/frustrated on losses
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.database import SessionLocal
from backend.models import (
    User, Account, Trade, Confluence, TradeConfluence,
    Rule, TradeRuleCheck, DailyNote, Subscription,
)
from backend.sync_common import calc_session

# ── Confluences (same template as the existing losing-trader script) ─────────
# Order matters — indices below reference these by position.
CONFLUENCES = [
    ("Order Block",              "#3b82f6"),   # 0
    ("FVG (Fair Value Gap)",     "#8b5cf6"),   # 1
    ("Break of Structure",       "#22c55e"),   # 2
    ("Ключевой уровень",         "#f59e0b"),   # 3
    ("Fibonacci 61.8%",          "#ef4444"),   # 4
    ("Зона спроса/предложения",  "#f97316"),   # 5
    ("Снятие ликвидности",       "#06b6d4"),   # 6  ← top setup
    ("Трендовая линия",          "#ec4899"),   # 7
]
LIQ_SWEEP = 6  # readability alias

# ── Rules (same template) ────────────────────────────────────────────────────
RULES = [
    ("Стоп-лосс обязателен",            "#ef4444", 0),
    ("Не более 1% риска на сделку",     "#f59e0b", 1),
    ("Не торговать после 2 убытков",    "#f97316", 2),
    ("Торговать только по тренду H1+",  "#22c55e", 3),
    ("Ждать подтверждение входа",       "#3b82f6", 4),
    ("Не торговать на новостях",        "#8b5cf6", 5),
]

# ── Per-trade labels — index matches mt5_history_2026_profitable.xlsx row ────
# (classification, emotion, setup_string, notes_html, timeframe, entry_quality,
#  exit_reason, market_context)
TRADE_LABELS = [
    # 0: 2026-01-05 Mon XAUUSD buy +$920
    ("A", "calm", "Снятие ликвидности",
     "Лонг XAUUSD после снятия азиатского минимума. Цена сняла ликвидность под ключевой уровень и развернулась. Дождался BOS на M15.",
     "H1", "exact", "hit_tp", "reversal"),
    # 1: 2026-01-05 Mon XAUUSD sell -$420
    ("C", "impatient", "Контртренд",
     "Поспешил с шортом против дневного тренда. Зацепился за трендовую — не сработало. Нарушение правила тренда.",
     "M15", "early", "hit_sl", "trend"),
    # 2: 2026-01-06 Tue XAUUSD buy +$900
    ("A+", "confident", "Снятие ликвидности + OB",
     "Идеальный сетап: ликвидность снята под уровень, вход от OB на H1. Подтверждение BOS на M15. R:R = 1:2.5.",
     "H1", "exact", "hit_tp", "trend"),
    # 3: 2026-01-06 Tue GBPUSD buy +$460
    ("A", "calm", "FVG + ключевой уровень",
     "Лонг GBPUSD на закрытие FVG. Цена откатилась к ключевому уровню — отскок чистый.",
     "H1", "ok", "hit_tp", "trend"),
    # 4: 2026-01-07 Wed XAUUSD buy +$920
    ("A+", "focused", "Снятие ликвидности + FVG",
     "Снятие ликвидности под уровень + закрытие FVG на H1. Двойное подтверждение, держал до TP.",
     "H1", "exact", "hit_tp", "trend"),
    # 5: 2026-01-07 Wed GBPUSD sell +$390
    ("A", "calm", "BOS",
     "Шорт GBPUSD после Break of Structure на H1. Откат к OB и продолжение вниз.",
     "H1", "ok", "hit_tp", "trend"),
    # 6: 2026-01-08 Thu XAUUSD buy -$500
    ("B", "anxious", "Откат",
     "Лонг от уровня после снятия ликвидности — но не дождался реакции. Цена пробила глубже. Стоп.",
     "M15", "early", "hit_sl", "flat"),
    # 7: 2026-01-08 Thu NAS100 sell -$760
    ("C", "frustrated", "Контртренд",
     "Шорт NAS против сильного восходящего тренда H1. Ловил вершину — попал в карман. NAS шорты не работают, надо завязывать.",
     "M15", "early", "hit_sl", "trend"),
    # 8: 2026-01-09 Fri XAUUSD sell +$410
    ("A", "patient", "Снятие ликвидности",
     "Снятие ликвидности над максимумом и разворот. Терпеливый вход после BOS вниз на M15.",
     "H1", "exact", "hit_tp", "reversal"),
    # 9: 2026-01-13 Tue GBPUSD buy +$440
    ("A", "calm", "Снятие ликвидности + key level",
     "GBPUSD снял минимум прошлой недели — отскок от ключевого уровня. BOS подтвердил.",
     "H1", "ok", "hit_tp", "reversal"),
    # 10: 2026-02-02 Mon GBPUSD buy +$460
    ("A", "confident", "Снятие ликвидности + OB",
     "Снятие ликвидности под уровень + OB на H1. Чистый отскок, дождался подтверждения.",
     "H1", "exact", "hit_tp", "reversal"),
    # 11: 2026-02-02 Mon GBPUSD sell -$300
    ("C", "impatient", "Контртренд",
     "Шорт против тренда — попытка поймать разворот. Стоп. Нарушение правила тренда H1+.",
     "M15", "early", "hit_sl", "trend"),
    # 12: 2026-02-04 Wed XAUUSD buy +$910
    ("A+", "focused", "Снятие ликвидности + Fibo + OB",
     "Тройное подтверждение: снятие ликвидности + откат к 61.8% фибо + OB на H1. Учебниковый вход.",
     "H1", "exact", "hit_tp", "trend"),
    # 13: 2026-02-10 Tue XAUUSD buy +$920
    ("A+", "confident", "Снятие ликвидности + OB",
     "Лонг от OB после снятия ликвидности. Идеальное исполнение. R:R = 1:3.",
     "H1", "exact", "hit_tp", "trend"),
    # 14: 2026-02-10 Tue NAS100 buy +$700
    ("A", "calm", "BOS + FVG",
     "NAS пробил локальный максимум — вход на ретесте FVG. Хороший импульс, держал до TP.",
     "H1", "ok", "hit_tp", "breakout"),
    # 15: 2026-02-12 Thu XAUUSD buy +$900
    ("A", "focused", "Снятие ликвидности + OB",
     "Снятие ликвидности под key level — разворот. Дождался BOS на M15, OB удержал.",
     "H1", "exact", "hit_tp", "reversal"),
    # 16: 2026-02-12 Thu NAS100 buy -$510
    ("C", "fomo", "Пробой",
     "FOMO-вход на пробое без подтверждения. Ложный пробой — стоп. Нарушение правила «ждать подтверждение».",
     "M15", "late", "hit_sl", "flat"),
    # 17: 2026-02-17 Tue XAUUSD buy +$920
    ("A+", "confident", "Снятие ликвидности + OB + FVG",
     "Лучший сетап: ликвидность + OB + FVG на одном уровне. Учебниковый вход, идеальная подготовка.",
     "H1", "exact", "hit_tp", "trend"),
    # 18: 2026-02-17 Tue GBPUSD sell -$310
    ("B", "calm", "Зона предложения",
     "Шорт от зоны предложения — слабая реакция. Стоп. Зона была размытой.",
     "M30", "ok", "hit_sl", "flat"),
    # 19: 2026-02-18 Wed NAS100 sell -$740
    ("C", "frustrated", "Контртренд",
     "Опять шорт NAS против тренда. Тенденция: я ловлю верха на NAS — это паттерн. Надо ограничить шорты на индексах.",
     "M15", "early", "hit_sl", "trend"),
    # 20: 2026-02-19 Thu GBPUSD sell +$410
    ("A", "calm", "BOS + OB",
     "GBPUSD сделал BOS вниз на H1 — вход от OB на ретесте. Чистый шорт по тренду.",
     "H1", "ok", "hit_tp", "trend"),
    # 21: 2026-03-02 Mon NAS100 buy +$730
    ("A", "calm", "Снятие ликвидности + key level",
     "NAS снял пятничный минимум — отскок от поддержки H4. Лонг по тренду, всё по чеклисту.",
     "H1", "ok", "hit_tp", "trend"),
    # 22: 2026-03-03 Tue XAUUSD buy +$920
    ("A+", "focused", "Снятие ликвидности + Fibo + OB",
     "Снятие ликвидности + 61.8% фибо + OB на одном уровне. Уверенный вход. R:R = 1:3.",
     "H1", "exact", "hit_tp", "trend"),
    # 23: 2026-03-03 Tue XAUUSD sell +$400
    ("A", "patient", "Снятие ликвидности + key level",
     "Редкий профитный шорт по золоту: снятие ликвидности над дневным максимумом + разворот. Закрыл у TP.",
     "H1", "ok", "hit_tp", "reversal"),
    # 24: 2026-03-04 Wed GBPUSD buy +$450
    ("A", "calm", "FVG + ключевой уровень",
     "Лонг от FVG + ключевой уровень. Чистый импульс на лондонском открытии.",
     "H1", "ok", "hit_tp", "trend"),
    # 25: 2026-03-04 Wed NAS100 sell -$750
    ("C", "impatient", "Контртренд",
     "Снова шорт NAS — снова стоп. Тренд H4 сильно бычий. ДОЛЖЕН исключить шорты на NAS из системы.",
     "M15", "early", "hit_sl", "trend"),
    # 26: 2026-03-05 Thu XAUUSD buy +$900
    ("A", "calm", "Снятие ликвидности + OB",
     "Снятие ликвидности и OB на H1. Хороший вход на ретесте, дождался подтверждения.",
     "H1", "ok", "hit_tp", "trend"),
    # 27: 2026-03-05 Thu XAUUSD sell -$400
    ("B", "impatient", "Зона предложения",
     "Шорт от зоны предложения — раннее срабатывание. Не дождался BOS вниз. Стоп.",
     "M15", "early", "hit_sl", "trend"),
    # 28: 2026-03-06 Fri NAS100 sell +$400
    ("A", "patient", "Снятие ликвидности + BOS",
     "Редкий профитный шорт на NAS — после снятия ликвидности над максимумом + BOS вниз. Закрыл рано чтобы зафиксировать.",
     "H1", "ok", "manual_profit", "reversal"),
    # 29: 2026-03-13 Fri GBPUSD sell -$300
    ("B", "calm", "Зона предложения",
     "Шорт от зоны — пятница, слабая реакция. Стоп. Зоны на пятницу часто не работают.",
     "M15", "ok", "hit_sl", "flat"),
    # 30: 2026-03-19 Thu XAUUSD buy -$500
    ("B", "anxious", "Откат",
     "Лонг от уровня — преждевременный вход, цена пошла глубже. Стоп. Не дождался реакции зоны.",
     "M15", "early", "hit_sl", "flat"),
    # 31: 2026-03-20 Fri NAS100 buy -$500
    ("B", "calm", "Снятие ликвидности",
     "Думал, что это снятие ликвидности с разворотом — оказалось продолжение пробоя. Стоп. Пятница — осторожнее.",
     "M15", "late", "hit_sl", "flat"),
    # 32: 2026-04-01 Wed GBPUSD buy +$450
    ("A", "confident", "Снятие ликвидности + FVG",
     "Снятие ликвидности и FVG на H1. Уверенный лонг, всё по чеклисту.",
     "H1", "exact", "hit_tp", "trend"),
    # 33: 2026-04-01 Wed NAS100 buy +$710
    ("A", "focused", "BOS + ключевой уровень",
     "NAS обновил максимум — лонг от key level на ретесте. Хороший импульс.",
     "H1", "ok", "hit_tp", "breakout"),
    # 34: 2026-04-02 Thu NAS100 sell -$740
    ("C", "frustrated", "Контртренд",
     "Снова шорт NAS, снова против тренда. Это устойчивый паттерн. Полностью исключаю NAS шорты из системы с этого момента.",
     "M15", "early", "hit_sl", "trend"),
    # 35: 2026-04-07 Tue GBPUSD sell +$390
    ("A", "calm", "BOS + OB",
     "BOS вниз на GBPUSD + OB на ретесте. Чистый шорт по тренду.",
     "H1", "ok", "hit_tp", "trend"),
    # 36: 2026-04-08 Wed GBPUSD buy -$310
    ("B", "anxious", "Снятие ликвидности",
     "Думал, что снятие — оказалось не дотянуло. Раннее срабатывание. Стоп.",
     "M15", "early", "hit_sl", "flat"),
    # 37: 2026-04-09 Thu GBPUSD buy +$450
    ("A", "calm", "Снятие ликвидности + OB",
     "Снятие ликвидности под уровень + OB. Чистый вход на ретесте.",
     "H1", "ok", "hit_tp", "reversal"),
    # 38: 2026-04-10 Fri GBPUSD buy -$300
    ("B", "impatient", "Откат",
     "Пятничный вход без подтверждения. Стоп. Пятница — повышенная осторожность.",
     "M15", "early", "hit_sl", "flat"),
    # 39: 2026-04-17 Fri XAUUSD buy -$500
    ("B", "calm", "Снятие ликвидности",
     "Думал, что снятие с разворотом — оказался настоящий пробой вниз. Стоп. Редкий проигрыш по золоту.",
     "M15", "ok", "hit_sl", "flat"),
    # 40: 2026-05-04 Mon XAUUSD buy +$920
    ("A+", "confident", "Снятие ликвидности + OB + FVG",
     "ЛУЧШИЙ СЕТАП МЕСЯЦА. Снятие ликвидности + OB + FVG на H1. Учебниковый вход с идеальной подготовкой.",
     "H1", "exact", "hit_tp", "trend"),
    # 41: 2026-05-05 Tue NAS100 sell -$750
    ("C", "frustrated", "Контртренд",
     "ПОСЛЕДНИЙ NAS шорт. Опять против тренда — опять стоп. Теперь точно завязываю с шортами на индексах.",
     "M15", "early", "hit_sl", "trend"),
]
assert len(TRADE_LABELS) == 42

# ── Trade → Confluence mapping (indices into CONFLUENCES) ────────────────────
# Снятие ликвидности (6) is dominant — tagged on 22 trades (18W / 4L = 82% WR).
TRADE_CONFLUENCES = {
    0:  [3, 6],             # Key level + Liq sweep
    1:  [5, 7],             # Supply + Trendline (counter-trend L)
    2:  [0, 2, 6],          # OB + BOS + Liq sweep
    3:  [1, 3],             # FVG + Key level
    4:  [1, 6],             # FVG + Liq sweep
    5:  [0, 2, 7],          # OB + BOS + Trendline support
    6:  [0, 3, 6],          # OB + Key level + Liq sweep (L — failed bounce)
    7:  [5, 7],             # Supply + Trendline (counter-trend L)
    8:  [3, 5, 6],          # Liq sweep + Key level + Supply
    9:  [3, 6],             # Liq sweep + Key level
    10: [0, 6],             # OB + Liq sweep
    11: [7],                # Trendline (counter-trend L)
    12: [0, 4, 6],          # OB + Fibo + Liq sweep (A+ multi)
    13: [0, 6],             # OB + Liq sweep — Fibo intentionally dropped so
                            # Fibonacci falls to 4 trades (< A_PLUS_MIN_TRADES)
                            # and Снятие ликвидности becomes the A+ winner by
                            # composite. See backend/routers/trades.py:811-834.
    14: [1, 2],             # FVG + BOS
    15: [0, 6],             # OB + Liq sweep
    16: [2, 5],             # BOS attempt + Supply (false breakout L)
    17: [0, 1, 4, 6],       # OB + FVG + Fibo + Liq sweep (best A+)
    18: [5],                # Supply zone (L)
    19: [7],                # Trendline (counter-trend L)
    20: [0, 2, 7],          # OB + BOS + Trendline
    21: [3, 6],             # Liq sweep + Key level
    22: [0, 4, 6],          # OB + Fibo + Liq sweep (A+ multi)
    23: [3, 5, 6],          # Liq sweep + Key level + Supply (rare short W)
    24: [1, 3],             # FVG + Key level
    25: [7],                # Trendline (counter-trend L)
    26: [0, 6],             # OB + Liq sweep
    27: [5],                # Supply zone (early L)
    28: [2, 6],             # BOS + Liq sweep (rare NAS sell W)
    29: [5],                # Supply zone (L)
    30: [0, 3],             # OB + Key level (failed L)
    31: [1, 2, 3, 6],       # FVG + BOS + Key + Liq sweep (failed L — even multi-conf can fail)
    32: [1, 6],             # FVG + Liq sweep
    33: [2, 3],             # BOS + Key level
    34: [7],                # Trendline (counter-trend L)
    35: [0, 2],             # OB + BOS
    36: [1, 3, 6],          # FVG + Key + Liq sweep (failed L)
    37: [0, 6],             # OB + Liq sweep
    38: [3],                # Key level (L)
    39: [0, 3, 6],          # OB + Key + Liq sweep (failed L)
    40: [0, 1, 4, 6],       # OB + FVG + Fibo + Liq sweep (best A+)
    41: [7],                # Trendline (counter-trend L)
}
assert len(TRADE_CONFLUENCES) == 42

# ── Rule checks (rule_index → {trade_index: followed}) ───────────────────────
# Design asymmetries the AI will quote:
#   Rule 3 (trend-only):    followed→26 longs (73% WR), broken→16 shorts (38% WR)
#   Rule 4 (wait confirm):  followed→exact/ok entries (high WR), broken→early/late
#   Rule 2 (2-loss pause):  followed mostly; broken on a few revenge-ish entries
#   Rule 5 (no news):       broken on the 4 worst NAS short losses (likely news days)
#   Rule 0 (always use SL): followed on ALL 42 — winning trader uses stops
#   Rule 1 (≤1% risk):      broken on the 5 over-sized NAS shorts

ALL = set(range(42))
WINS = {0, 2, 3, 4, 5, 8, 9, 10, 12, 13, 14, 15, 17, 20, 21, 22, 23, 24, 26, 28, 32, 33, 35, 37, 40}
LOSSES = ALL - WINS

LONGS = {0, 2, 3, 4, 6, 9, 10, 12, 13, 14, 15, 16, 17, 21, 22, 24, 26, 30, 31, 32, 33, 36, 37, 38, 39, 40}
SHORTS = ALL - LONGS

# Early/late entries — these break rule 4
NO_CONFIRMATION = {1, 6, 7, 11, 16, 18, 19, 25, 27, 30, 31, 34, 36, 38, 41}

# Oversized NAS shorts — break rule 1
OVERSIZED = {7, 19, 25, 34, 41}

# "News-day" trades — break rule 5
NEWS_DAY = {7, 16, 19, 34}

# Revenge entries (taken after 2+ losses in a row)
REVENGE = {30, 31, 39}

RULE_CHECKS = {
    # Rule 0: Стоп-лосс обязателен — 100% followed
    0: {i: True for i in ALL},
    # Rule 1: Не более 1% риска — broken on oversized NAS shorts
    1: {i: (i not in OVERSIZED) for i in ALL},
    # Rule 2: Не торговать после 2 убытков — broken on revenge entries
    2: {i: (i not in REVENGE) for i in ALL},
    # Rule 3: Торговать только по тренду H1+ — broken on all shorts
    3: {i: (i in LONGS) for i in ALL},
    # Rule 4: Ждать подтверждение входа — broken on early/late entries
    4: {i: (i not in NO_CONFIRMATION) for i in ALL},
    # Rule 5: Не торговать на новостях — broken on news-day trades
    5: {i: (i not in NEWS_DAY) for i in ALL},
}

# ── Diary entries (Russian, winning-trader voice) ─────────────────────────────
JOURNALS = [
    ("2026-01-12", 5,
     "<h2>Старт года уверенный</h2>"
     "<p>Первая неделя — 5 сделок, 4 в плюсе. Главное открытие: <strong>снятие ликвидности</strong> — мой главный паттерн. "
     "Когда цена снимает ликвидность под/над ключевой уровень и идёт обратно — это работает лучше всего.</p>"
     "<p>План: сосредоточиться на этом сетапе, фильтровать остальное.</p>"),

    ("2026-01-13", 4,
     "<p>Хороший вход на GBP — снятие минимума прошлой недели + ключевой уровень. +$440. "
     "Паттерн повторяется: ликвидность снята → разворот → профит.</p>"),

    ("2026-02-09", 3,
     "<h2>Январь закрыт</h2>"
     "<p>Итоги: 10 сделок, 7 в плюсе. Главная проблема — шорты на NAS. Тренд бычий, а я ловлю верха.</p>"
     "<p><strong>Урок:</strong> На NAS только лонги. Шорты — только при чётком развороте.</p>"),

    ("2026-02-17", 5,
     "<h2>Идеальная сделка</h2>"
     "<p>XAUUSD long: снятие ликвидности + OB + FVG на одном уровне. R:R = 1:3. +$920.</p>"
     "<p>Когда совпадают 3 фактора — вхожу без сомнений. Это мой A+ сетап.</p>"),

    ("2026-02-28", 3,
     "<h2>Февраль: дисциплина и анализ</h2>"
     "<p>Февраль: +$3.5k. Снова отличные результаты на золоте, опять стопы на NAS шортах.</p>"
     "<p>Записываю правило: <strong>NAS только лонг после BOS</strong>.</p>"),

    ("2026-03-03", 5,
     "<p>Лучший день: 2 сделки, обе в плюсе. XAU лонг +$920 (тройное подтверждение), "
     "XAU шорт +$400 (редкий профитный шорт — снятие ликвидности над дневным максимумом).</p>"),

    ("2026-03-13", 4,
     "<h2>Пятницы — слабое место</h2>"
     "<p>Заметил паттерн: на пятницах WR падает. Зоны не работают, ликвидность размытая. "
     "Решение: пятница только A+ сетапы.</p>"),

    ("2026-03-20", 3,
     "<p>Стоп на NAS лонге — думал, что снятие ликвидности, оказалось продолжение пробоя. "
     "Урок: даже мой главный паттерн нужно проверять контекстом. Пятница — осторожнее.</p>"),

    ("2026-04-01", 5,
     "<h2>Старт апреля сильный</h2>"
     "<p>Два входа — два в плюсе. GBP лонг (FVG + ликвидность) и NAS лонг (BOS + key level). "
     "Когда работаю по системе — результат стабильный.</p>"),

    ("2026-04-09", 5,
     "<h2>Снятие ликвидности — мой эдж</h2>"
     "<p>Сделал анализ: из 22 сделок с тегом «Снятие ликвидности» — 18 в плюсе (82% WR). "
     "Это мой главный паттерн, теперь только его и торгую.</p>"
     "<p>Остальные сетапы — только как подтверждение.</p>"),

    ("2026-04-30", 4,
     "<h2>Апрель: финал месяца</h2>"
     "<p>Апрель: +$2k. Снова два стопа на NAS шортах — окончательно исключаю их из системы. "
     "Без NAS шортов мой WR был бы 70%+.</p>"
     "<p>План на май: <strong>NAS — только лонги</strong>. Без исключений.</p>"),

    ("2026-05-05", 4,
     "<h2>Последний NAS шорт</h2>"
     "<p>Не смог удержаться, попробовал ещё раз шорт NAS — снова -$750. Это уже не ошибка, это паттерн. "
     "С сегодняшнего дня: 0 NAS шортов до конца года.</p>"
     "<p>Итог 4 месяцев: +$7k, WR ~60%, PF 1.83. Дисциплина окупается.</p>"),
]


# MT5 ticket range assigned by scripts/generate_demo_mt5_profitable.py.
# Used to auto-find the account holding these 42 trades, so no --account-id
# flag is required from the caller.
TICKET_START = 205891701
TICKET_END = 205891742  # inclusive


def _autodetect_account_id(db, user: User) -> int | None:
    """Find the user's account holding trades with our generator's ticket range.

    Returns the account_id if exactly one match, None if 0 or multiple.
    Falling back to None lets main() print a helpful error instead of
    silently labeling the wrong account.
    """
    rows = (
        db.query(Trade.account_id, Account.name, Account.id)
        .join(Account, Account.id == Trade.account_id)
        .filter(
            Account.user_id == user.id,
            Trade.mt5_ticket >= TICKET_START,
            Trade.mt5_ticket <= TICKET_END,
        )
        .distinct()
        .all()
    )
    accounts = {r[0]: r[1] for r in rows}
    if not accounts:
        return None
    if len(accounts) > 1:
        print("Multiple accounts hold these trades — pass --account-id to choose:")
        for aid, name in accounts.items():
            print(f"  --account-id {aid}  ({name or 'unnamed'})")
        return None
    return next(iter(accounts))


def main():
    parser = argparse.ArgumentParser(
        description="Label imported profitable-trader trades (42 trades from mt5_history_2026_profitable.xlsx)"
    )
    parser.add_argument("--username", required=True, help="Username owning the imported account")
    parser.add_argument("--account-id", type=int, default=None,
                        help="Optional override; auto-detected by MT5 ticket range if omitted")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == args.username).first()
        if not user:
            print(f"User '{args.username}' not found")
            return

        account_id = args.account_id
        if account_id is None:
            account_id = _autodetect_account_id(db, user)
            if account_id is None:
                print("Could not auto-detect the account.")
                print(f"Make sure mt5_history_2026_profitable.xlsx is imported for user '{args.username}'.")
                print(f"Expected MT5 tickets in range [{TICKET_START}, {TICKET_END}].")
                return
            print(f"Auto-detected account #{account_id} by MT5 ticket range")

        account = db.query(Account).filter(
            Account.id == account_id, Account.user_id == user.id,
        ).first()
        if not account:
            print(f"Account id={account_id} not found for user '{args.username}'")
            return

        trades = db.query(Trade).filter(
            Trade.account_id == account.id
        ).order_by(Trade.open_time).all()

        if not trades:
            print(f"No trades on account {account.id} — import the XLSX first!")
            return

        print(f"Found {len(trades)} trades on account #{account.id} ({account.name or 'unnamed'}) for user '{args.username}'")

        if len(trades) != 42:
            print(f"WARNING: expected 42 trades, found {len(trades)} — labeling what we can")

        # ── Ensure Pro subscription so AI tabs work in the demo ─────────
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        if not sub:
            sub = Subscription(user_id=user.id, plan="pro", status="active")
            db.add(sub)
        elif sub.plan != "pro":
            sub.plan = "pro"
            sub.status = "active"
        db.flush()
        print("✓ Pro subscription active")

        # ── Clean any prior links on THESE trades (account-scoped) ──────
        trade_ids = [t.id for t in trades]
        db.query(TradeConfluence).filter(TradeConfluence.trade_id.in_(trade_ids)).delete(synchronize_session=False)
        db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id.in_(trade_ids)).delete(synchronize_session=False)
        db.flush()

        # ── Confluences are per-user; keep existing where possible ──────
        # If the user has the same templates already (e.g. from labeling the
        # other demo account), reuse them by name. Otherwise create fresh.
        existing_conf = {c.name: c for c in db.query(Confluence).filter(Confluence.user_id == user.id).all()}
        confluences: list[Confluence] = []
        for name, color in CONFLUENCES:
            c = existing_conf.get(name)
            if c is None:
                c = Confluence(user_id=user.id, name=name, color=color)
                db.add(c)
                db.flush()
            confluences.append(c)
        print(f"✓ {len(confluences)} confluences ready (reused or created)")

        existing_rules = {r.name: r for r in db.query(Rule).filter(Rule.user_id == user.id).all()}
        rules: list[Rule] = []
        for name, color, order in RULES:
            r = existing_rules.get(name)
            if r is None:
                r = Rule(user_id=user.id, name=name, color=color, order_index=order)
                db.add(r)
                db.flush()
            rules.append(r)
        print(f"✓ {len(rules)} rules ready (reused or created)")

        # ── Per-trade labels ─────────────────────────────────────────────
        labeled = 0
        for i, trade in enumerate(trades):
            if i >= len(TRADE_LABELS):
                break
            cls, emo, setup, notes, tf, eq, ex_reason, mkt = TRADE_LABELS[i]
            trade.classification = cls
            trade.emotion = emo
            trade.setup = setup
            trade.notes = notes
            trade.timeframe = tf
            trade.entry_quality = eq
            trade.exit_reason = ex_reason
            trade.market_context = mkt
            trade.session = calc_session(trade.open_time, account.timezone)
            labeled += 1
        print(f"✓ {labeled} trades labeled")

        # ── Trade ↔ Confluence links ────────────────────────────────────
        link_count = 0
        for trade_idx, conf_indices in TRADE_CONFLUENCES.items():
            if trade_idx >= len(trades):
                continue
            for ci in conf_indices:
                if ci < len(confluences):
                    db.add(TradeConfluence(
                        trade_id=trades[trade_idx].id,
                        confluence_id=confluences[ci].id,
                    ))
                    link_count += 1
        print(f"✓ {link_count} confluence links created")

        # ── Trade ↔ Rule checks ─────────────────────────────────────────
        check_count = 0
        for rule_idx, checks in RULE_CHECKS.items():
            if rule_idx >= len(rules):
                continue
            for trade_idx, followed in checks.items():
                if trade_idx < len(trades):
                    db.add(TradeRuleCheck(
                        trade_id=trades[trade_idx].id,
                        rule_id=rules[rule_idx].id,
                        followed=followed,
                    ))
                    check_count += 1
        print(f"✓ {check_count} rule checks created")

        # ── Diary entries (replace existing for this user) ──────────────
        # If the user labeled the other demo account first, those diary
        # entries are from the losing trader. Replace with this account's.
        db.query(DailyNote).filter(DailyNote.user_id == user.id).delete()
        db.flush()
        for date_str, mood, content in JOURNALS:
            db.add(DailyNote(user_id=user.id, date=date_str, mood=mood, content=content))
        print(f"✓ {len(JOURNALS)} diary entries created")

        db.commit()
        print(f"\n✅ Done. Account #{account.id} for '{args.username}' is fully labeled.")

    finally:
        db.close()


if __name__ == "__main__":
    main()
