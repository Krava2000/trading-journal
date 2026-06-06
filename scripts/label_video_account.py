"""
Label imported trades for the video demo account.

Usage:
    python -m scripts.label_video_account --username VladGG

Run AFTER importing video_demo_trades.csv via the UI.
This script adds: confluences, rules, trade labels (emotion, classification,
setup, notes, timeframe, entry_quality, exit_reason, market_context),
confluence links, rule checks, diary entries, and AI analysis.
"""

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.database import SessionLocal
from backend.models import (
    User, Account, Trade, Confluence, TradeConfluence,
    Rule, TradeRuleCheck, DailyNote, Subscription,
)
from backend.sync_common import calc_session

# ── Confluences (same as demo) ───────────────────────────────────────────────
CONFLUENCES = [
    ("Order Block",              "#3b82f6"),
    ("FVG (Fair Value Gap)",     "#8b5cf6"),
    ("Break of Structure",       "#22c55e"),
    ("Ключевой уровень",         "#f59e0b"),
    ("Fibonacci 61.8%",          "#ef4444"),
    ("Зона спроса/предложения",  "#f97316"),
    ("Снятие ликвидности",       "#06b6d4"),
    ("Трендовая линия",          "#ec4899"),
]

# ── Rules (same as demo) ─────────────────────────────────────────────────────
RULES = [
    ("Стоп-лосс обязателен",           "#ef4444", 0),
    ("Не более 1% риска на сделку",     "#f59e0b", 1),
    ("Не торговать после 2 убытков",    "#f97316", 2),
    ("Торговать только по тренду H1+",  "#22c55e", 3),
    ("Ждать подтверждение входа",       "#3b82f6", 4),
    ("Не торговать на новостях",        "#8b5cf6", 5),
]

# ── Per-trade labels ─────────────────────────────────────────────────────────
# Index matches CSV row order (0-based).
# (classification, emotion, setup, notes, timeframe, entry_quality, exit_reason, market_context)
TRADE_LABELS = [
    # 0: XAUUSD buy +1620
    ("A+", "confident", "Пробой", "Чистый пробой азиатского диапазона на Лондоне. Вход после BOS на M5, стоп за OB. Идеальное исполнение.", "H1", "exact", "hit_tp", "breakout"),
    # 1: XAUUSD sell -380
    ("B", "impatient", "Разворот", "Поспешил с шортом — не дождался подтверждения. Свеча поглощения ещё не закрылась.", "M15", "early", "hit_sl", "trend"),
    # 2: EURUSD sell +405
    ("A", "calm", "Продолжение тренда", "Доллар укрепился после CPI. Дождался отката и вошёл по тренду.", "M30", "ok", "manual_profit", "trend"),
    # 3: XAUUSD buy +1304
    ("A+", "confident", "Отскок от уровня", "Учебниковый отскок от недельной поддержки. Order Block + FVG на H4 совпали.", "H4", "exact", "hit_tp", "reversal"),
    # 4: XAUUSD sell -192
    ("C", "frustrated", "Контртренд", "Пошёл против тренда. Тренд на H1 был бычий, а я ловил разворот на M15.", "M15", "late", "hit_sl", "trend"),
    # 5: XAUUSD sell +585
    ("A", "calm", "Разворот", "Двойная вершина на H1 с медвежьим поглощением. BOS подтвердил.", "H1", "ok", "hit_tp", "reversal"),
    # 6: EURUSD buy -270
    ("B", "anxious", "Откат", "Ожидал отскок от уровня, но он не состоялся. Вход был ранним.", "M30", "early", "hit_sl", "flat"),
    # 7: XAUUSD sell -1050
    ("C", "angry", "Контртренд", "РЕВАНШ-ТРЕЙД. После убытка хотел отбить — увеличил лот, вошёл без сетапа, нарушил ВСЕ правила.", "M5", "early", "hit_sl", "trend"),
    # 8: US500 sell +90
    ("B", "calm", "Разворот", "Шорт от сопротивления после ложного пробоя. Небольшой плюс.", "H1", "ok", "manual_profit", "reversal"),
    # 9: XAUUSD buy -425
    ("B", "frustrated", "Фибоначчи", "Вынесло по стопу на 2 пипса, потом цена ушла в мою сторону. Стоп стоял правильно.", "M30", "ok", "hit_sl", "flat"),
    # 10: XAUUSD buy -165 (filler)
    ("B", "calm", "Откат", "Вход от уровня — цена не отреагировала. Рабочий день.", "M15", "ok", "hit_sl", "flat"),
    # 11: EURUSD sell +220 (filler)
    ("B", "calm", "Продолжение тренда", "Шорт по тренду на откате. Спокойный день.", "M30", "ok", "manual_profit", "trend"),
    # 12: US500 buy +66 (filler)
    ("B", "calm", "Отскок от уровня", "Лонг от ключевого уровня. Небольшой плюс.", "H1", "ok", "manual_profit", "reversal"),
    # 13: XAUUSD buy +675 (filler)
    ("B", "calm", "Откат", "Вход от ключевого уровня + фибо. Спокойный день.", "H1", "ok", "manual_profit", "trend"),
    # 14: XAUUSD sell -195 (filler)
    ("B", "calm", "Скальп", "Скальп от сопротивления — реакция слабая. Рабочий убыток.", "M15", "ok", "hit_sl", "flat"),
    # 15: XAUUSD buy +1540
    ("A+", "confident", "Фибоначчи", "Вход на 61.8% от предыдущего свинга. OB + FVG — тройное подтверждение.", "H1", "exact", "hit_tp", "trend"),
    # 16: XAUUSD sell +585
    ("A", "calm", "Разворот", "Медвежье поглощение в зоне предложения на H4. Всё по чеклисту.", "H4", "ok", "hit_tp", "reversal"),
    # 17: BTCUSD buy +560
    ("B", "calm", "Пробой", "BTC пробил сопротивление с объёмом. Уменьшенный лот на овернайт.", "H4", "ok", "manual_profit", "breakout"),
    # 18: EURUSD sell +250
    ("A", "calm", "Продолжение тренда", "Доллар укрепился на NFP. Дождался отката ПОСЛЕ публикации.", "M30", "ok", "manual_profit", "trend"),
    # 19: XAUUSD buy -195
    ("B", "anxious", "Откат", "Вошёл слишком рано — не дождался реакции от зоны.", "M15", "early", "hit_sl", "flat"),
    # 20: XAUUSD buy -1270
    ("C", "frustrated", "Пробой", "Ложный пробой — попался в ловушку. Вошёл на M15 без подтверждения на H1.", "M15", "late", "hit_sl", "flat"),
    # 21: XAUUSD sell +670
    ("A+", "patient", "Продолжение тренда", "После убытка — пауза, анализ. Вошёл когда всё совпало: BOS на H1, OB, зона предложения.", "H1", "exact", "hit_tp", "trend"),
    # 22: US500 buy +225
    ("A", "calm", "Отскок от уровня", "Двойное дно + снятие ликвидности ниже минимума. Классический Spring.", "H1", "ok", "hit_tp", "reversal"),
    # 23: XAUUSD buy +1344
    ("A+", "confident", "Фибоначчи", "Идеальный вход на 61.8% фибо + OB + FVG. R:R = 1:3.", "H1", "exact", "hit_tp", "trend"),
    # 24: EURUSD buy -270
    ("C", "anxious", "Продолжение тренда", "Не учёл позиционирование перед FOMC. Нарушил правило «не торговать на новостях».", "M30", "ok", "hit_sl", "flat"),
    # 25: EURUSD sell -230 (filler)
    ("B", "calm", "Продолжение тренда", "Не дождался подтверждения на M30. Рабочий убыток.", "M30", "early", "hit_sl", "flat"),
    # 26: XAUUSD sell -820
    ("C", "impatient", "Контртренд", "Пытался ловить вершину. Тренд на H1 бычий, а я шорчу на M15.", "M15", "early", "hit_sl", "trend"),
    # 27: XAUUSD buy +885
    ("A+", "confident", "Продолжение тренда", "Отскок от восходящей трендовой + OB на H1. Всё по чеклисту.", "H1", "exact", "hit_tp", "trend"),
    # 28: XAUUSD sell +198
    ("B", "calm", "Скальп", "Скальп от зоны предложения. Взял быстрый профит.", "M15", "ok", "manual_profit", "flat"),
    # 29: US500 buy -39
    ("B", "frustrated", "Откат", "Слишком тесный стоп — вынесло шпилькой.", "M30", "ok", "hit_sl", "trend"),
    # 30: XAUUSD buy +1850
    ("A+", "confident", "Пробой", "ЛУЧШАЯ СДЕЛКА МЕСЯЦА. Подготовка с вечера, план на 3 сценария. Держал ВЕСЬ ДЕНЬ.", "H1", "exact", "hit_tp", "trend"),
    # 31: XAUUSD buy +625 (filler)
    ("A", "focused", "Продолжение тренда", "Отскок от восходящей трендовой. BOS на M5, вход чистый.", "H1", "ok", "hit_tp", "trend"),
    # 32: BTCUSD sell +140
    ("B", "calm", "Разворот", "Шорт от двойной вершины на BTC. Закрыл раньше TP.", "H1", "ok", "manual_profit", "reversal"),
    # 33: XAUUSD sell -420
    ("B", "impatient", "Разворот", "Ранний шорт — зона предложения не сработала.", "M15", "early", "hit_sl", "trend"),
    # 34: XAUUSD buy +1216
    ("A", "confident", "Пробой", "Лондонский пробой с продолжением. Вход после BOS.", "H1", "exact", "hit_tp", "breakout"),
    # 35: EURUSD sell +300
    ("A", "focused", "Продолжение тренда", "Доллар крепчает — всё по тренду. Чистый вход на откате.", "H1", "ok", "manual_profit", "trend"),
    # 36: XAUUSD sell +625
    ("A", "calm", "Разворот", "Разворот от ключевого сопротивления. OB + медвежье поглощение.", "H4", "ok", "hit_tp", "reversal"),
    # 37: XAUUSD buy -425
    ("B", "frustrated", "Отскок от уровня", "Ожидал отскок, но цена пробила вниз.", "M15", "ok", "hit_sl", "flat"),
    # 38: EURUSD buy +280 (filler)
    ("A", "calm", "Продолжение тренда", "Лонг EUR от поддержки. Откат к уровню, BOS на M30.", "H1", "ok", "manual_profit", "trend"),
    # 39: XAUUSD sell -656
    ("C", "impatient", "Контртренд", "Последний день месяца — хотелось закрыть в плюсе. Вошёл против тренда.", "M15", "early", "hit_sl", "trend"),
    # 40: XAUUSD buy +1144
    ("A", "confident", "Продолжение тренда", "Лонг от зоны спроса после BOS на H1. Стоп за структуру.", "H1", "exact", "hit_tp", "trend"),
    # 41: EURUSD sell +280
    ("A", "calm", "Продолжение тренда", "EUR слабеет, ключевой уровень пробит. Чистый вход на откате.", "H1", "ok", "manual_profit", "trend"),
    # 42: XAUUSD sell +725
    ("A+", "focused", "Разворот", "Зона предложения + снятие ликвидности + FVG + фибо 61.8%. R:R = 1:3.", "H4", "ok", "hit_tp", "reversal"),
    # 43: BTCUSD buy +375
    ("A", "calm", "Фибоначчи", "Свинг от фибо 61.8% — OB + FVG совпали с уровнем.", "H4", "ok", "manual_profit", "trend"),
    # 44: XAUUSD buy -204
    ("B", "calm", "Откат", "Вход на откате к OB, но без подтверждения. Рабочий убыток.", "M15", "early", "hit_sl", "flat"),
    # 45: XAUUSD sell +285 (filler)
    ("B", "calm", "Разворот", "Шорт от зоны предложения. Закрыл у TP.", "M15", "ok", "hit_tp", "reversal"),
    # 46: US500 sell +96
    ("A", "calm", "Разворот", "Шорт от сопротивления — ложный пробой вверх с откатом.", "H1", "ok", "hit_tp", "reversal"),
    # 47: XAUUSD buy +1504
    ("A+", "confident", "Фибоначчи", "OB + FVG + 61.8% фибо — тройное совпадение. Держал весь день.", "H1", "exact", "hit_tp", "trend"),
    # 48: XAUUSD sell -255
    ("B", "calm", "Скальп", "Шпилька выбила стоп. Идея была верной. Принимаю.", "M15", "ok", "hit_sl", "flat"),
    # 49: EURUSD buy +380
    ("A", "calm", "Фибоначчи", "Откат к фибо 61.8% + FVG. Уверенный вход.", "H1", "ok", "manual_profit", "trend"),
    # 50: XAUUSD sell +685
    ("A", "focused", "Продолжение тренда", "Шорт по нисходящему тренду на H1. BOS подтвердил.", "H1", "exact", "hit_tp", "trend"),
]

# ── Trade → Confluence mapping (by trade index → list of confluence indices) ──
TRADE_CONFLUENCES = {
    0: [0, 2],           # Order Block, BOS
    1: [5],              # Supply/Demand zone (reversal)
    2: [3],              # Key level (trend continuation)
    3: [0, 1, 3],        # OB, FVG, Key level
    4: [7],              # Trendline (counter-trend)
    5: [6],              # Liquidity sweep
    6: [3, 7],           # Key level, Trendline (bounce attempt)
    7: [7],              # Trendline (revenge)
    8: [3, 6],           # Key level, Liq sweep (S&P reversal)
    9: [4],              # Fibonacci
    10: [3, 7],          # Key level, Trendline (bounce attempt)
    11: [3],             # Key level (trend continuation)
    12: [3],             # Key level (S&P bounce)
    13: [3, 4],          # Key level, Fibonacci
    14: [5],             # Supply/Demand zone (scalp)
    15: [0, 1, 4],       # OB, FVG, Fib
    16: [5],             # Supply zone
    17: [2],             # BOS
    18: [3],             # Key level (NFP trend)
    19: [1, 5],          # FVG, Supply (early)
    20: [7],             # Trendline (false breakout)
    21: [0, 2, 5],       # OB, BOS, Supply
    22: [3, 6],          # Key level, Liq sweep
    23: [0, 1, 4],       # OB, FVG, Fib
    24: [3],             # Key level (before FOMC)
    25: [3],             # Key level (no confirmation)
    26: [7],             # Trendline (counter-trend)
    27: [0, 7],          # OB, Trendline
    28: [5],             # Supply/Demand zone (scalp)
    29: [3, 7],          # Key level, Trendline (tight stop)
    30: [0, 2],          # OB, BOS
    31: [2, 7],          # BOS, Trendline
    32: [5],             # Supply/Demand zone (BTC double top)
    33: [5],             # Supply/Demand zone (early short)
    34: [2],             # BOS
    35: [3],             # Key level (EUR trend)
    36: [0, 3],          # OB, Key level
    37: [3, 7],          # Key level, Trendline
    38: [3],             # Key level (EUR support)
    39: [7],             # Trendline (counter-trend)
    40: [2, 3],          # BOS, Key level
    41: [3],             # Key level (EUR trend)
    42: [1, 4, 6],       # FVG, Fib, Liq
    43: [0, 1, 4],       # OB, FVG, Fib (BTC fib)
    44: [0, 1],          # OB, FVG (early entry)
    45: [3],             # Key level (reversal)
    46: [6],             # Liq sweep
    47: [0, 1, 4],       # OB, FVG, Fib
    48: [7],             # Trendline (scalp spike)
    49: [1, 4],          # FVG, Fib
    50: [2],             # BOS
}

# ── Rule checks (rule_index → {trade_index: followed}) ──────────────────────
RULE_CHECKS = {
    0: {0: True, 2: True, 3: True, 5: True, 8: True, 9: True, 15: True,
        16: True, 17: True, 18: True, 21: True, 22: True, 23: True,
        27: True, 28: True, 30: True, 32: True, 34: True, 35: True,
        36: True, 40: True, 41: True, 42: True, 43: True, 47: True, 49: True, 50: True,
        7: True},
    1: {0: True, 2: True, 3: True, 5: True, 9: True, 15: True, 16: True,
        18: True, 21: True, 23: True, 27: True, 30: True, 34: True, 35: True,
        40: True, 41: True, 42: True, 47: True, 49: True, 50: True,
        7: False, 20: False, 26: False, 39: False},
    2: {7: False, 15: True, 21: True, 27: True, 40: True, 47: True},
    3: {0: True, 2: True, 3: True, 5: True, 9: True, 15: True, 16: True,
        18: True, 21: True, 23: True, 27: True, 30: True, 34: True, 35: True,
        40: True, 41: True, 42: True, 47: True, 49: True, 50: True,
        4: False, 7: False, 8: False, 26: False, 39: False},
    4: {0: True, 3: True, 5: True, 9: True, 15: True, 16: True, 21: True,
        23: True, 27: True, 30: True, 34: True, 42: True, 47: True,
        1: False, 6: False, 19: False, 20: False, 28: False, 33: False},
    5: {18: True, 35: True, 41: True, 24: False},
}

# ── Diary entries ────────────────────────────────────────────────────────────
JOURNALS = [
    ("2026-02-03", 5, "<h2>Первый день — отличный старт</h2>"
     "<p>Начал вести дневник. Первая сделка — пробой азиатского диапазона на золоте. "
     "Всё прошло по плану: дождался подтверждения, вошёл, держал до TP. +1620$.</p>"
     "<p><strong>Урок дня:</strong> Подготовка с вечера = спокойствие утром.</p>"),

    ("2026-02-12", 1, "<h2>Худший день. Точка перелома.</h2>"
     "<p>РЕВАНШ-ТРЕЙД. Увеличил лот, вошёл без сетапа, на эмоциях. -1050$.</p>"
     "<p><strong>Решение:</strong> Добавляю правило — после 2 убытков подряд, перерыв 1 час.</p>"),

    ("2026-02-28", 4, "<h2>Итоги февраля</h2>"
     "<p>10 сделок, WR 50%. Паттерны нарушений: нетерпение, контртренд, реванш.</p>"
     "<p>Цель на март: 0 реванш-трейдов, WR > 60%.</p>"),

    ("2026-03-02", 4, "<p>Хороший старт месяца. Вход на 61.8% фибо + OB — чистый A+ сетап. +1540$.</p>"),

    ("2026-03-09", 2, "<p>Ложный пробой — попался в ловушку. -1270$. Больно.</p>"
     "<p>Но! Не стал отыгрываться. Закрыл терминал. Правило 2 убытков не нарушил. Это прогресс.</p>"),

    ("2026-03-10", 4, "<p>Вчерашний анализ помог. Сегодня вошёл только когда ВСЁ совпало. +670$.</p>"
     "<p>Паттерн: после убытка → пауза → анализ → качественный вход.</p>"),

    ("2026-03-17", 5, "<h2>Чеклист = результат</h2>"
     "<p>Прошёл по всем 6 правилам перед входом. Результат: A+ сделка, +885$.</p>"
     "<p><strong>Вывод:</strong> Чеклист отсеивает плохие сделки.</p>"),

    ("2026-03-20", 5, "<h2>Лучшая сделка!</h2>"
     "<p>+1850$. Подготовка с вечера, план на 3 сценария, держал ВЕСЬ ДЕНЬ.</p>"
     "<p>Главное достижение — доверял анализу и не трогал позицию.</p>"),

    ("2026-03-31", 3, "<h2>Итоги марта</h2>"
     "<p>0 реванш-трейдов — цель достигнута! 22 сделки, WR ~64%.</p>"
     "<p>Дневник реально помогает. Когда записываешь ошибки — они перестают повторяться.</p>"),

    ("2026-04-01", 5, "<h2>Сильный день</h2>"
     "<p>Два входа — два плюса. Золото +1144$, EUR +280$.</p>"
     "<p>Когда не гонюсь за количеством и беру только лучшие сетапы — результат стабильный.</p>"),

    ("2026-04-02", 5, "<p>Шорт XAUUSD A+, +725$. Четвёрное подтверждение: зона предложения + ликвидность + FVG + фибо.</p>"
     "<p>Шорты теперь работают не хуже лонгов. Прогресс.</p>"),

    ("2026-04-06", 4, "<p>Три сделки закрыты: золото A+ (+1504$), S&P шорт (+96$), BTC свинг (+375$).</p>"
     "<p>OB + FVG + фибо 61.8% = мой лучший сетап. Записываю как шаблон.</p>"),

    ("2026-04-07", 4, "<h2>Три входа, два в плюсе</h2>"
     "<p>Шорт золота +685$, EUR лонг +380$. Один стоп -255$.</p>"
     "<p>Последние 10 сделок: 8 в плюсе (80% WR). Торгую по системе.</p>"),
]


def main():
    parser = argparse.ArgumentParser(description="Label imported trades for video demo")
    parser.add_argument("--username", required=True, help="Username of the account to label")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == args.username).first()
        if not user:
            print(f"User '{args.username}' not found")
            return

        tz_by_account = {a.id: a.timezone for a in db.query(Account).filter(Account.user_id == user.id)}
        account_ids = list(tz_by_account)
        if not account_ids:
            print("No accounts found for this user")
            return

        trades = db.query(Trade).filter(
            Trade.account_id.in_(account_ids)
        ).order_by(Trade.open_time).all()

        if not trades:
            print("No trades found — import the CSV first!")
            return

        print(f"Found {len(trades)} trades for user {args.username}")

        if len(trades) != len(TRADE_LABELS):
            print(f"WARNING: Expected {len(TRADE_LABELS)} trades, found {len(trades)}. Labeling what we can.")

        # ── Ensure Pro subscription ──────────────────────────────────
        sub = db.query(Subscription).filter(Subscription.user_id == user.id).first()
        if not sub:
            sub = Subscription(user_id=user.id, plan="pro", status="active")
            db.add(sub)
        elif sub.plan != "pro":
            sub.plan = "pro"
            sub.status = "active"
        db.flush()
        print("✓ Pro subscription active")

        # ── Clean up old links first (before deleting confluences/rules) ──
        trade_ids = [t.id for t in trades]
        db.query(TradeConfluence).filter(TradeConfluence.trade_id.in_(trade_ids)).delete(synchronize_session=False)
        db.query(TradeRuleCheck).filter(TradeRuleCheck.trade_id.in_(trade_ids)).delete(synchronize_session=False)
        db.flush()

        # ── Create confluences ───────────────────────────────────────
        db.query(Confluence).filter(Confluence.user_id == user.id).delete()
        db.flush()

        confluences = []
        for name, color in CONFLUENCES:
            c = Confluence(user_id=user.id, name=name, color=color)
            db.add(c)
            db.flush()
            confluences.append(c)
        print(f"✓ {len(confluences)} confluences created")

        # ── Create rules ─────────────────────────────────────────────
        db.query(Rule).filter(Rule.user_id == user.id).delete()
        db.flush()

        rules = []
        for name, color, order in RULES:
            r = Rule(user_id=user.id, name=name, color=color, order_index=order)
            db.add(r)
            db.flush()
            rules.append(r)
        print(f"✓ {len(rules)} rules created")

        # ── Label trades ─────────────────────────────────────────────
        for i, trade in enumerate(trades):
            if i >= len(TRADE_LABELS):
                break
            classification, emotion, setup, notes, timeframe, entry_quality, exit_reason, market_context = TRADE_LABELS[i]
            trade.classification = classification
            trade.emotion = emotion
            trade.setup = setup
            trade.notes = notes
            trade.timeframe = timeframe
            trade.entry_quality = entry_quality
            trade.exit_reason = exit_reason
            trade.market_context = market_context
            trade.session = calc_session(trade.open_time, tz_by_account.get(trade.account_id, "UTC"))
        print(f"✓ {min(len(trades), len(TRADE_LABELS))} trades labeled")

        # ── Trade ↔ Confluence links ─────────────────────────────────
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

        # ── Trade ↔ Rule checks ──────────────────────────────────────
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

        # ── Diary entries ────────────────────────────────────────────
        db.query(DailyNote).filter(DailyNote.user_id == user.id).delete()
        db.flush()

        for date_str, mood, content in JOURNALS:
            db.add(DailyNote(
                user_id=user.id,
                date=date_str,
                mood=mood,
                content=content,
            ))
        print(f"✓ {len(JOURNALS)} diary entries created")


        db.commit()
        print(f"\n✅ Done! User '{args.username}' is fully labeled and ready for video.")

    finally:
        db.close()


if __name__ == "__main__":
    main()
