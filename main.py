from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Set
import random
import time
import re
from openai import OpenAI
from dotenv import load_dotenv
import os
from pathlib import Path
from datetime import datetime

load_dotenv()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

if not OPENROUTER_API_KEY:
    print("ВНИМАНИЕ: OPENROUTER_API_KEY не найден в переменных окружения")
    exit(1)

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

MODEL = "arcee-ai/trinity-large-preview:free"


TICK_DURATION_SEC = 5
MAX_TICKS = 17
ENGAGEMENT_RANGE = 250.0
PROXIMITY_DEATH = 5.0

class Height(Enum):
    M = "М"
    S = "С"
    V = "В"

class TargetType(Enum):
    BAL = "Баллистика"
    LOW = "Низколетящая"
    CAR = "Носитель"
    PLN = "Самолёт"

@dataclass
class Target:
    id: int
    type: TargetType
    azimuth: float
    height: Height
    distance: float
    speed: float
    birth_tick: int
    time_to_release: Optional[int] = None
    released_targets: List[int] = field(default_factory=list)
    time_on_channel: Optional[int] = None
    flight_time: int = 0

    def calculate_flight_time(self, dist_km: float) -> int:
        rocket_speed = random.uniform(3.4, 4.4)
        target_speed_kms = self.speed / 3.6
        closing_speed = rocket_speed + target_speed_kms
        if closing_speed < 0.5:
            closing_speed = 0.5
        seconds = dist_km / closing_speed
        return max(3, round(seconds / TICK_DURATION_SEC))

@dataclass
class AirDefenseState:
    tick: int = 0
    bisector: float = 0.0
    bisector_target: Optional[float] = None
    turn_speed: float = 60.0
    sector_width: float = 90.0
    channels_total: int = 8
    channels_busy: Set[int] = field(default_factory=set)

    targets: List[Target] = field(default_factory=list)
    next_target_id: int = 1
    destroyed: List[int] = field(default_factory=list)
    game_over: bool = False
    engagement_range: float = ENGAGEMENT_RANGE

    def get_sector_range(self) -> tuple:
        half = self.sector_width / 2
        min_az = (self.bisector - half) % 360
        max_az = (self.bisector + half) % 360
        return min_az, max_az

    def is_in_sector(self, az: float) -> bool:
        min_az, max_az = self.get_sector_range()
        if max_az > min_az:
            return min_az <= az <= max_az
        return az >= min_az or az <= max_az

    def advance_turn(self):
        if self.bisector_target is None:
            return
        diff = (self.bisector_target - self.bisector + 180) % 360 - 180
        step = min(abs(diff), self.turn_speed) * (1 if diff > 0 else -1)
        self.bisector = (self.bisector + step) % 360
        if abs(diff) <= self.turn_speed / 2:
            self.bisector = self.bisector_target % 360
            self.bisector_target = None

    def start_capture(self, target_id: int) -> bool:
        tgt = next((t for t in self.targets if t.id == target_id), None)
        if not tgt:
            return False
        if not self.is_in_sector(tgt.azimuth):
            return False
        if target_id in self.channels_busy:
            return False
        if len(self.channels_busy) >= self.channels_total:
            return False
        self.channels_busy.add(target_id)
        tgt.time_on_channel = 0
        tgt.flight_time = tgt.calculate_flight_time(tgt.distance)
        return True

def scenario_step(state: AirDefenseState, log_func):
    t = state.tick

    if t == 0 and not hasattr(state, 'group1'):
        state.group1 = True
        count = random.randint(3, 5)
        base_az = random.uniform(350, 370) % 360
        log_func(f"\n[{t:2d}] Появилась ГРУППА 1 ({count} целей) ~ север")
        for _ in range(count):
            tid = state.next_target_id
            state.next_target_id += 1
            typ = random.choices([TargetType.BAL, TargetType.LOW, TargetType.CAR, TargetType.PLN],
                                 weights=[20, 30, 15, 25], k=1)[0]
            az = (base_az + random.uniform(-12, 12)) % 360
            dist = random.uniform(160, 240)
            speed = random.uniform(8, 25) if typ != TargetType.BAL else random.uniform(30, 40)
            h = Height.M if typ == TargetType.LOW else random.choice([Height.S, Height.V])
            tgt = Target(tid, typ, az, h, dist, speed, t)
            if typ == TargetType.CAR:
                tgt.time_to_release = random.randint(6, 12)
            if typ == TargetType.BAL:
                tgt.distance = dist + 50
            state.targets.append(tgt)
            log_func(f"   #{tid:2d} {typ.value:<10} {az:5.1f}° {dist:4.0f} км")

    if t == 8 and not hasattr(state, 'group2'):
        state.group2 = True
        count = random.randint(4, 6)
        base_az = random.uniform(60, 110)
        log_func(f"\n[{t:2d}] Появилась ГРУППА 2 ({count} целей) ~ восток/юго-восток")
        for _ in range(count):
            tid = state.next_target_id
            state.next_target_id += 1
            typ = random.choices([TargetType.BAL, TargetType.LOW, TargetType.CAR, TargetType.PLN],
                                 weights=[25, 20, 30, 15], k=1)[0]
            az = (base_az + random.uniform(-15, 15)) % 360
            dist = random.uniform(170, 250)
            speed = random.uniform(9, 26) if typ != TargetType.BAL else random.uniform(30, 40)
            h = Height.M if typ == TargetType.LOW else random.choice([Height.S, Height.V])
            tgt = Target(tid, typ, az, h, dist, speed, t)
            if typ == TargetType.CAR:
                tgt.time_to_release = random.randint(5, 11)
            if typ == TargetType.BAL:
                tgt.distance = dist + 50
            state.targets.append(tgt)
            log_func(f"   #{tid:2d} {typ.value:<10} {az:5.1f}° {dist:4.0f} км")


def advance_targets(state: AirDefenseState, log_func):
    for tgt in state.targets[:]:
        if tgt.id in state.destroyed:
            continue

        tgt.distance -= tgt.speed * 1.0

        if tgt.distance <= PROXIMITY_DEATH:
            if tgt.type in (TargetType.LOW, TargetType.BAL):
                log_func(f"\n{'═'*75}\n[ПРОРЫВ] Цель #{tgt.id} ({tgt.type.value}) на {tgt.distance:.1f} км → ЗРДН УНИЧТОЖЕН!\n{'═'*75}")
                state.game_over = True
                return
            else:
                log_func(f"[ ] Цель #{tgt.id} прошла над позицией ({tgt.distance:.0f} км)")
            state.destroyed.append(tgt.id)
            state.channels_busy.discard(tgt.id)
            continue

        if tgt.id in state.channels_busy:
            tgt.time_on_channel = (tgt.time_on_channel or 0) + 1

            if not state.is_in_sector(tgt.azimuth):
                log_func(f"[Срыв наведения] Цель #{tgt.id} вышла из сектора во время полёта → ракета потеряна")
                state.channels_busy.discard(tgt.id)
                continue

            if tgt.time_on_channel >= tgt.flight_time:
                if tgt.distance <= state.engagement_range and state.is_in_sector(tgt.azimuth):
                    log_func(f"[УСПЕХ] Уничтожена цель #{tgt.id} ({tgt.type.value}) на {tgt.distance:.0f} км")
                    state.destroyed.append(tgt.id)
                    state.channels_busy.discard(tgt.id)
                else:
                    log_func(f"[ПРОМАХ] Цель #{tgt.id} — ракета не достигла")
                    state.channels_busy.discard(tgt.id)

        if tgt.type == TargetType.CAR and tgt.time_to_release is not None:
            tgt.time_to_release -= 1
            if tgt.time_to_release <= 0:
                cnt = random.randint(1, 3)
                log_func(f"[{state.tick:2d}] Носитель #{tgt.id} выпустил {cnt} низколетящих")
                for _ in range(cnt):
                    rid = state.next_target_id
                    state.next_target_id += 1
                    rak = Target(rid, TargetType.LOW, tgt.azimuth + random.uniform(-18, 18),
                                 Height.M, tgt.distance * random.uniform(0.5, 0.85),
                                 random.uniform(10, 18), state.tick)
                    state.targets.append(rak)
                    tgt.released_targets.append(rid)
                tgt.time_to_release = None


def render_situation(state: AirDefenseState) -> str:
    lines = []
    min_az, max_az = state.get_sector_range()
    sector = f"{min_az:05.1f}–{max_az:05.1f}°" if min_az < max_az else f"{min_az:05.1f}°…360°/0°…{max_az:05.1f}°"

    lines.append(f"ТИК {state.tick:2d}/{MAX_TICKS}   Биссектриса: {state.bisector:05.1f}°   Сектор: {sector}")
    lines.append(f"Каналы: {len(state.channels_busy)}/{state.channels_total} заняты {sorted(state.channels_busy)}")
    lines.append("")

    active = [t for t in state.targets if t.id not in state.destroyed]
    if not active:
        lines.append("Нет активных целей")
        return "\n".join(lines)

    lines.append(" №  Тип          Азимут   Выс  Дист  t_пуск  t_сопр/полёт  Статус")
    for t in sorted(active, key=lambda x: x.id):
        status = "в секторе" if state.is_in_sector(t.azimuth) else "вне сектора"
        trel = f"{t.time_to_release:4d}" if t.time_to_release is not None else "  - "
        tsop = f"{t.time_on_channel or 0:2d}/{t.flight_time:2d}" if t.id in state.channels_busy else "  -  "
        lines.append(f"{t.id:3d} {t.type.value:<12} {t.azimuth:6.1f}°  {t.height.value}  {t.distance:4.0f}  {trel}   {tsop}     {status}")
    return "\n".join(lines)


def parse_llm_response(text: str) -> List[dict]:

    commands = []
    text = text.strip().upper()

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue

        m_sector = re.match(r'СЕКТОР\s+АЗИМУТ\s+НА\s+(\d{1,3})', line)
        if m_sector:
            deg = int(m_sector.group(1)) % 360
            commands.append({"type": "bis", "deg": deg})
            continue

        m_target = re.match(r'ЦЕЛЬ\s+(\d{1,2})\s+НА\s+СОПРОВОЖДЕНИЕ', line)
        if m_target:
            tid = int(m_target.group(1))
            commands.append({"type": "capture", "tid": tid})
            continue

    return commands

def build_prompt(state: AirDefenseState) -> str:
    situation = render_situation(state)
    return f"""Ты — оператор зенитно-ракетного дивизиона. Твоя задача — не допустить прорыва к позиции.

ЖЁСТКИЕ ПРАВИЛА (нарушение любого из них = проигрыш):

1. Нельзя брать цель на сопровождение, если она НЕ В СЕКТОРЕ на момент команды.
   Если цель вне сектора — сначала доверни биссектрису, потом бери.

2. Если во время полёта ракеты цель вышла из сектора (или ты сам довернул сектор) — ракета теряет наведение и сразу самоуничтожается. Поэтому НЕЛЬЗЯ довернуть сектор, пока ракета в полёте к важной цели!

3. Приоритет поражения, брать как можно больше целей для сопровождения за раз:
   - Баллистика (самая опасная, самая быстрая)
   - Низколетящие цели (особенно те, которые только что выпущены носителем)
   - Носители (пока они не выпустили ракеты)
   - Обычные самолёты

4. Поворот биссектрисы занимает время (~60° за тик).

5. Если ничего не происходит, то и не нужно отдавать команды. Если нет целей, то не нужно поворачивать биссектриссу.

ДОПУСТИМЫЕ КОМАНДЫ (строго в этом формате, можно несколько подряд):
Сектор азимут на <число от 0 до 359>
Цель <номер цели> на сопровождение

Отвечай ТОЛЬКО командами. Никаких объяснений, никаких комментариев, никаких лишних слов.

Текущее состояние:

{situation}

Твои команды прямо сейчас (только команды):"""


def query_llm(prompt: str) -> str:
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Ты — оператор ЗРДН. Отвечай ТОЛЬКО командами в указанном формате. "
                        "Без объяснений, без рассуждений, без лишнего текста. "
                        "Допустимые команды:\n"
                        "Сектор азимут на <число от 0 до 359>\n"
                        "Цель <номер цели> на сопровождение\n"
                        "Можно несколько команд подряд, каждая с новой строки."
                    )
                },
                {"role": "user", "content": prompt}
            ],
            temperature=0.25,
            max_tokens=180,
            top_p=0.95,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        print(f"Ошибка при запросе к модели: {e}")
        return ""


def run_llm_mode(number):
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    log_path = log_dir / f"run_{number}.txt"

    log_lines = []

    def log(*args, **kwargs):
        print(*args, **kwargs)
        line = " ".join(str(a) for a in args)
        if "end" in kwargs:
            line += kwargs["end"]
        else:
            line += "\n"
        log_lines.append(line)

    random.seed(42)
    state = AirDefenseState()

    log(f"LLM-режим запущен • модель: {MODEL}")
    log("═" * 90)

    while state.tick <= MAX_TICKS and not state.game_over:
        situation_str = render_situation(state)
        log(situation_str)
        log("─" * 90)

        prompt = build_prompt(state)
        log("Ожидание ответа модели...", end="", flush=True)

        answer = query_llm(prompt)
        log(" готово\n")

        log("Ответ модели:")
        log(answer if answer else "[пустой ответ]")
        log("─" * 60)

        cmds = parse_llm_response(answer)

        executed = []
        for c in cmds:
            if c["type"] == "bis":
                state.bisector_target = c["deg"]
                executed.append(f"Бис на {c['deg']}")
            elif c["type"] == "capture":
                tid = c["tid"]
                if state.start_capture(tid):
                    executed.append(f"Взята цель #{tid}")
                else:
                    executed.append(f"Не удалось взять #{tid}")

        if executed:
            log("Выполнено: " + ", ".join(executed))
        else:
            log("Модель не дала валидных команд")

        scenario_step(state, log)
        advance_targets(state, log)
        state.advance_turn()

        state.tick += 1
        time.sleep(1.2)

    log("═" * 90)
    if state.game_over:
        log("Итог: ПОРАЖЕНИЕ — прорыв")
    else:
        log("Итог: Время вышло (17 тиков) — прорыва не было")
    log("═" * 90)

    with open(log_path, "w", encoding="utf-8") as f:
        f.write("\n".join(log_lines))

    print(f"\nПолный лог прогона сохранён в: {log_path}")


if __name__ == "__main__":
    for i in range(1, 31):
        run_llm_mode(i)