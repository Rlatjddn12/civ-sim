import pygame
import random
import math
import os
from collections import deque, defaultdict

# ----------------------------
# 설정
# ----------------------------
MAP_W, MAP_H = 160, 100
TILE = 6
MAP_PX_W = MAP_W * TILE
MAP_PX_H = MAP_H * TILE

BASE_W, BASE_H = 1280, 720
FPS = 60
HIST = 320

MASK_PATH = "earth_mask.png"
MASK_BRIGHT_IS_OCEAN = False

MAX_ANIMALS = 2600
PLANT_CAP_PER_TILE = 3.2
PLANT_DRAW_THRESHOLD = 0.28

MIN_PANEL_W = 320
MIN_W = MAP_PX_W + MIN_PANEL_W
MIN_H = MAP_PX_H

# 멸종/재정착 튜닝
ANIMAL_RESEED_COOLDOWN = 900   # 동물 전멸 후 이 정도 시간 지나면 재이주
PLANT_RESEED_COOLDOWN = 700    # 식물 너무 적으면 씨앗 재유입
RESEED_BATCH_ANIMALS = 90      # 한 번 재이주 때 들어오는 동물 수(총합)
RESEED_BATCH_PLANTS = 22       # 한 번 씨앗 재유입 때 던지는 점 수(종당)

# ----------------------------
# 유틸
# ----------------------------
def clamp(x, a=0.0, b=1.0):
    return a if x < a else b if x > b else x

def lerp(a, b, t):
    return a + (b - a) * t

def color_lerp(c1, c2, t):
    t = clamp(t)
    return (int(lerp(c1[0], c2[0], t)),
            int(lerp(c1[1], c2[1], t)),
            int(lerp(c1[2], c2[2], t)))

# ----------------------------
# 종 정의
# ----------------------------
class Species:
    def __init__(self, sid, name, kind, color,
                 opt_temp, tol_temp,
                 land_pref,
                 speed=0.0,
                 seed_spread=0.0,
                 bite=0.0,
                 metabolism=0.0):
        self.sid = sid
        self.name = name
        self.kind = kind
        self.color = color
        self.opt_temp = opt_temp
        self.tol_temp = tol_temp
        self.land_pref = land_pref
        self.speed = speed
        self.seed_spread = seed_spread
        self.bite = bite
        self.metabolism = metabolism

# ----------------------------
# 월드
# ----------------------------
class World:
    def __init__(self, seed=None):
        self.seed = seed if seed is not None else random.randint(0, 10**9)
        self.rng = random.Random(self.seed)
        self.t = 0

        # 기후 상태 (초기값 조금 더 지구스러운 범위로)
        self.global_temp = self.rng.uniform(0.52, 0.62)
        self.co2 = self.rng.uniform(0.38, 0.62)
        self.ice = self.rng.uniform(0.03, 0.14)
        self.aerosol = self.rng.uniform(0.00, 0.04)
        self.orbit = self.rng.uniform(0.45, 0.55)
        self.o2 = self.rng.uniform(0.04, 0.12)

        # ✅ 재난 빈도/강도 완화 (초반 빙하기 폭주 줄이기)
        self.disaster_rate = self.rng.uniform(0.0025, 0.0090)
        self.storminess = self.rng.uniform(0.2, 0.7)

        self.height = [[0.0]*MAP_W for _ in range(MAP_H)]
        self.temp = [[0.0]*MAP_W for _ in range(MAP_H)]
        self.nut = [[0.0]*MAP_W for _ in range(MAP_H)]
        self.ice_tile = [[0.0]*MAP_W for _ in range(MAP_H)]

        if os.path.exists(MASK_PATH):
            ok = self._load_earth_mask(MASK_PATH)
            if not ok:
                self._gen_random_continents()
        else:
            self._gen_random_continents()

        self._rebuild_fields(full=True)

    def is_ocean(self, x, y):
        return self.height[y][x] < 0.5

    def _smooth(self, grid, iters=4):
        for _ in range(iters):
            ng = [[0.0]*MAP_W for _ in range(MAP_H)]
            for y in range(MAP_H):
                for x in range(MAP_W):
                    s = 0.0
                    c = 0
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            yy = (y + dy) % MAP_H
                            xx = (x + dx) % MAP_W
                            s += grid[yy][xx]
                            c += 1
                    ng[y][x] = s / c
            grid[:] = ng

    def _gen_random_continents(self):
        for y in range(MAP_H):
            for x in range(MAP_W):
                self.height[y][x] = self.rng.random()
        self._smooth(self.height, iters=7)
        for y in range(MAP_H):
            for x in range(MAP_W):
                self.height[y][x] = 0.40 if self.height[y][x] < 0.48 else 0.60

    def _load_earth_mask(self, path):
        try:
            img = pygame.image.load(path).convert()
            img = pygame.transform.smoothscale(img, (MAP_W, MAP_H))
        except Exception:
            return False

        for y in range(MAP_H):
            for x in range(MAP_W):
                r, g, b, *_ = img.get_at((x, y))
                bright = (r + g + b) / (3 * 255.0)
                ocean = (bright > 0.5) if MASK_BRIGHT_IS_OCEAN else (bright < 0.5)
                self.height[y][x] = 0.40 if ocean else 0.60
        return True

    def _rebuild_fields(self, full=False):
        # 온도
        for y in range(MAP_H):
            lat = abs((y / (MAP_H - 1)) * 2 - 1)
            for x in range(MAP_W):
                base = 1.0 - lat
                noise = (self.rng.random() - 0.5) * (0.06 if full else 0.04)
                t = 0.58*base + 0.42*self.global_temp + noise
                if self.is_ocean(x, y):
                    t = 0.80*t + 0.20*0.56
                t -= 0.06 * self.ice_tile[y][x]
                self.temp[y][x] = clamp(t)

        # 영양분
        for y in range(MAP_H):
            for x in range(MAP_W):
                coast = 0.0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy = (y + dy) % MAP_H
                        xx = (x + dx) % MAP_W
                        if self.is_ocean(xx, yy) != self.is_ocean(x, y):
                            coast += 0.06

                t = self.temp[y][x]
                climate_bonus = 0.16 * (1.0 - abs(t - 0.55))

                if self.is_ocean(x, y):
                    base = 0.22
                    self.nut[y][x] = clamp(base + 0.75*coast + 0.08*climate_bonus + (self.rng.random()-0.5)*0.10)
                else:
                    base = 0.48
                    self.nut[y][x] = clamp(base + 0.32*coast + 0.34*climate_bonus + (self.rng.random()-0.5)*0.12)

        # 타일 얼음
        for y in range(MAP_H):
            lat = abs((y / (MAP_H - 1)) * 2 - 1)
            for x in range(MAP_W):
                t = self.temp[y][x]
                freeze = clamp((0.46 - t) / 0.10)
                melt = clamp((t - 0.54) / 0.10)
                target = freeze * (0.35 + 0.65*self.ice) * (0.35 + 0.65*lat)
                if self.is_ocean(x, y):
                    target *= 0.85
                cur = self.ice_tile[y][x]
                cur = clamp(cur + 0.05*(target - cur) - 0.08*melt)
                self.ice_tile[y][x] = cur

    def step_climate(self, mean_photo, pop_animals):
        self.t += 1

        # 궤도: 흔들림 완화
        self.orbit = clamp(self.orbit + self.rng.uniform(-0.0018, 0.0018))

        # CO2
        volcanic_background = 0.0012
        self.co2 = clamp(
            self.co2 + volcanic_background - 0.0030*(mean_photo - 0.38) + self.rng.uniform(-0.0010, 0.0010),
            0.22, 0.90
        )

        # 에어로졸 감소
        self.aerosol = clamp(self.aerosol * 0.980)

        # ✅ 얼음 변화 완화(빙하기 폭주 방지)
        if self.global_temp < 0.44:
            self.ice = clamp(self.ice + 0.0035 + 0.0025*(0.44 - self.global_temp))
        elif self.global_temp > 0.55:
            self.ice = clamp(self.ice - 0.0075 - 0.0040*(self.global_temp - 0.55))
        else:
            self.ice = clamp(self.ice + self.rng.uniform(-0.0010, 0.0010))

        greenhouse = 0.26 * (self.co2 - 0.50)
        albedo_cool = 0.22 * (self.ice ** 0.85)     # ✅ 알베도 쿨링 약화
        aerosol_cool = 0.30 * self.aerosol          # ✅ 에어로졸 영향 약화
        orbit_term = 0.07 * (self.orbit - 0.50)

        # ✅ "기준점으로 끌어당김" 댐퍼: 폭주 억제
        anchor = 0.56
        anchor_pull = 0.020 * (anchor - self.global_temp)

        self.global_temp = clamp(
            self.global_temp
            + greenhouse - albedo_cool - aerosol_cool + orbit_term
            + anchor_pull
            + self.rng.uniform(-0.003, 0.003),
            0.08, 0.92
        )

        # 이벤트
        event = None
        if self.rng.random() < self.disaster_rate:
            roll = self.rng.random()
            if roll < 0.20:
                self.aerosol = clamp(self.aerosol + self.rng.uniform(0.10, 0.28))
                self.co2 = clamp(self.co2 + self.rng.uniform(-0.02, 0.05), 0.22, 0.90)
                event = "IMPACT"
            elif roll < 0.65:
                self.aerosol = clamp(self.aerosol + self.rng.uniform(0.06, 0.18))
                self.co2 = clamp(self.co2 + self.rng.uniform(0.04, 0.10), 0.22, 0.90)
                event = "VOLCANO"
            else:
                # ✅ ORBIT_SWING 폭을 줄임
                self.orbit = clamp(self.orbit + self.rng.choice([-0.08, 0.08]))
                event = "ORBIT_SWING"

        self.storminess = clamp(self.storminess + self.rng.uniform(-0.008, 0.008))

        # 타일 갱신
        if self.t % 25 == 0:
            self._rebuild_fields(full=True)
        else:
            for _ in range(420):
                x = self.rng.randrange(MAP_W); y = self.rng.randrange(MAP_H)
                lat = abs((y / (MAP_H - 1)) * 2 - 1)
                base = 1.0 - lat
                noise = (self.rng.random() - 0.5) * 0.04
                t = 0.58*base + 0.42*self.global_temp + noise
                if self.is_ocean(x, y):
                    t = 0.80*t + 0.20*0.56
                t -= 0.06 * self.ice_tile[y][x]
                self.temp[y][x] = clamp(t)
                self.nut[y][x] = clamp(self.nut[y][x] + (self.rng.random()-0.5)*0.02)

            for _ in range(420):
                x = self.rng.randrange(MAP_W); y = self.rng.randrange(MAP_H)
                lat = abs((y / (MAP_H - 1)) * 2 - 1)
                t = self.temp[y][x]
                freeze = clamp((0.46 - t) / 0.10)
                melt = clamp((t - 0.54) / 0.10)
                target = freeze * (0.35 + 0.65*self.ice) * (0.35 + 0.65*lat)
                if self.is_ocean(x, y):
                    target *= 0.85
                cur = self.ice_tile[y][x]
                cur = clamp(cur + 0.05*(target - cur) - 0.08*melt)
                self.ice_tile[y][x] = cur

        # ✅ 산소: 완전 0 고착 방지용 "기본 생산" 아주 약하게
        baseline_o2 = 0.0015
        if pop_animals > 0:
            self.o2 = clamp(self.o2 + baseline_o2 + 0.014*(mean_photo - 0.35) + self.rng.uniform(-0.0012, 0.0012))
        else:
            self.o2 = clamp(self.o2 + baseline_o2 - 0.0025)

        return event

# ----------------------------
# 동물
# ----------------------------
class Animal:
    __slots__ = ("x","y","energy","sid")
    def __init__(self, x, y, sid, energy=1.0):
        self.x = x
        self.y = y
        self.sid = sid
        self.energy = energy

# ----------------------------
# 시뮬
# ----------------------------
class Sim:
    def __init__(self, seed=None):
        self.world = World(seed=seed)
        self.rng = random.Random(self.world.seed ^ 0xC0FFEE)

        self.species = self._make_species()

        self.plant_bio = {}
        for sp in self.species:
            if sp.kind == "plant":
                self.plant_bio[sp.sid] = [[0.0]*MAP_W for _ in range(MAP_H)]

        self.animals = []
        self._seed_initial_life()

        self.hist_pop_anim = deque(maxlen=HIST)
        self.hist_plant = deque(maxlen=HIST)
        self.hist_temp = deque(maxlen=HIST)
        self.hist_o2 = deque(maxlen=HIST)
        self.hist_co2 = deque(maxlen=HIST)
        self.hist_ice = deque(maxlen=HIST)

        self.event_text = ""
        self.event_timer = 0

        self.view_mode = 3  # 1 plants, 2 animals, 3 both

        # ✅ 멸종/회복 타이머
        self.last_animals_nonzero_t = self.world.t
        self.last_plants_ok_t = self.world.t

    def _make_species(self):
        s = []
        sid = 0
        s.append(Species(sid, "Polar Moss", "plant", (180, 235, 210), opt_temp=0.28, tol_temp=0.18, land_pref=0.95, seed_spread=0.55)); sid += 1
        s.append(Species(sid, "Temperate Flora", "plant", (70, 220, 110), opt_temp=0.55, tol_temp=0.20, land_pref=0.95, seed_spread=0.65)); sid += 1
        s.append(Species(sid, "Tropical Flora", "plant", (40, 190, 70), opt_temp=0.70, tol_temp=0.18, land_pref=0.90, seed_spread=0.70)); sid += 1
        s.append(Species(sid, "Desert Shrub", "plant", (190, 200, 90), opt_temp=0.78, tol_temp=0.20, land_pref=0.98, seed_spread=0.35)); sid += 1
        s.append(Species(sid, "Plankton", "plant", (70, 220, 200), opt_temp=0.62, tol_temp=0.22, land_pref=0.05, seed_spread=0.70)); sid += 1

        s.append(Species(sid, "Polar Grazer", "herb", (240, 240, 245), opt_temp=0.32, tol_temp=0.16, land_pref=0.95, speed=0.70, bite=0.85, metabolism=0.045)); sid += 1
        s.append(Species(sid, "Temperate Grazer", "herb", (255, 220, 120), opt_temp=0.55, tol_temp=0.18, land_pref=0.95, speed=0.75, bite=0.95, metabolism=0.050)); sid += 1
        s.append(Species(sid, "Tropical Grazer", "herb", (255, 180, 110), opt_temp=0.70, tol_temp=0.18, land_pref=0.92, speed=0.85, bite=1.00, metabolism=0.055)); sid += 1
        s.append(Species(sid, "Predator", "pred", (255, 90, 90), opt_temp=0.62, tol_temp=0.22, land_pref=0.93, speed=0.90, bite=1.20, metabolism=0.060)); sid += 1
        return s

    def _temp_fit(self, sp, t):
        pen = abs(t - sp.opt_temp) / max(1e-6, sp.tol_temp)
        return math.exp(-pen)

    def _habitat_fit(self, sp, is_ocean):
        return clamp((1.0 - sp.land_pref) if is_ocean else sp.land_pref, 0.02, 1.0)

    def _seed_initial_life(self):
        # 식물 기후대에 씨앗 배치
        for sp in self.species:
            if sp.kind != "plant":
                continue
            for _ in range(16):
                self._seed_one_plant_patch(sp.sid, amount=self.rng.uniform(0.9, 1.6))

        # 동물
        self._spawn_animals(5, 110)
        self._spawn_animals(6, 150)
        self._spawn_animals(7, 130)
        self._spawn_animals(8, 35)

    def _seed_one_plant_patch(self, plant_sid, amount=1.2):
        sp = self.species[plant_sid]
        grid = self.plant_bio[plant_sid]
        for _try in range(2500):
            x = self.rng.randrange(MAP_W)
            y = self.rng.randrange(MAP_H)
            ocean = self.world.is_ocean(x, y)
            hf = self._habitat_fit(sp, ocean)
            if hf < 0.65:
                continue
            t = self.world.temp[y][x]
            if self._temp_fit(sp, t) < 0.60:
                continue
            grid[y][x] = clamp(grid[y][x] + amount, 0.0, PLANT_CAP_PER_TILE)
            return True
        return False

    def _spawn_animals(self, sid, n):
        sp = self.species[sid]
        for _ in range(n):
            for _try in range(3000):
                x = self.rng.randrange(MAP_W)
                y = self.rng.randrange(MAP_H)
                ocean = self.world.is_ocean(x, y)
                if self._habitat_fit(sp, ocean) < 0.70:
                    continue
                t = self.world.temp[y][x]
                if self._temp_fit(sp, t) < 0.62:
                    continue
                self.animals.append(Animal(x, y, sid, energy=self.rng.uniform(0.9, 1.4)))
                break

    def _mean_photo(self):
        plant_sum = 0.0
        for grid in self.plant_bio.values():
            for y in range(0, MAP_H, 3):
                row = grid[y]
                for x in range(0, MAP_W, 3):
                    plant_sum += row[x]
        return clamp(plant_sum / (MAP_W*MAP_H) * 0.9, 0.0, 1.0)

    def _plant_total_sample(self):
        s = 0.0
        for _ in range(240):
            x = self.rng.randrange(MAP_W)
            y = self.rng.randrange(MAP_H)
            for grid in self.plant_bio.values():
                s += grid[y][x]
        return s / 240

    def _plant_presence_score(self):
        # 식물 "살아있음" 정도(빠른 판정)
        score = 0
        for grid in self.plant_bio.values():
            for _ in range(120):
                x = self.rng.randrange(MAP_W)
                y = self.rng.randrange(MAP_H)
                if grid[y][x] > 0.35:
                    score += 1
        return score  # 0~120*종수 정도

    def step(self):
        mean_photo = self._mean_photo()
        event = self.world.step_climate(mean_photo=mean_photo, pop_animals=len(self.animals))
        if event:
            self.event_text = event
            self.event_timer = 140

        self._step_plants()
        self._step_animals()

        # ✅ 멸종/회복 트래킹
        if len(self.animals) > 0:
            self.last_animals_nonzero_t = self.world.t

        plant_score = self._plant_presence_score()
        if plant_score > 30:
            self.last_plants_ok_t = self.world.t

        # ✅ 재정착: 동물 전멸하면 일정 시간 뒤 기후 맞는 곳에 재이주
        if len(self.animals) == 0 and (self.world.t - self.last_animals_nonzero_t) > ANIMAL_RESEED_COOLDOWN:
            # 초식 위주로 넣고, 포식자는 조금만
            self._spawn_animals(6, int(RESEED_BATCH_ANIMALS*0.55))
            self._spawn_animals(7, int(RESEED_BATCH_ANIMALS*0.35))
            self._spawn_animals(5, int(RESEED_BATCH_ANIMALS*0.10))
            self._spawn_animals(8, max(8, int(RESEED_BATCH_ANIMALS*0.08)))
            self.last_animals_nonzero_t = self.world.t
            self.event_text = "RECOLONIZATION (ANIMALS)"
            self.event_timer = 160

        # ✅ 재정착: 식물이 너무 죽으면 씨앗 재유입
        if (self.world.t - self.last_plants_ok_t) > PLANT_RESEED_COOLDOWN:
            for sp in self.species:
                if sp.kind != "plant":
                    continue
                for _ in range(RESEED_BATCH_PLANTS):
                    self._seed_one_plant_patch(sp.sid, amount=self.rng.uniform(0.6, 1.2))
            self.last_plants_ok_t = self.world.t
            self.event_text = "RESEED (PLANTS)"
            self.event_timer = 160

        # 그래프
        self.hist_pop_anim.append(len(self.animals))
        self.hist_plant.append(self._plant_total_sample())
        self.hist_temp.append(self.world.global_temp)
        self.hist_o2.append(self.world.o2)
        self.hist_co2.append(self.world.co2)
        self.hist_ice.append(self.world.ice)

        if self.event_timer > 0:
            self.event_timer -= 1

    def _step_plants(self):
        for sp in self.species:
            if sp.kind != "plant":
                continue

            grid = self.plant_bio[sp.sid]

            for _ in range(1400):
                x = self.rng.randrange(MAP_W)
                y = self.rng.randrange(MAP_H)
                ocean = self.world.is_ocean(x, y)
                hf = self._habitat_fit(sp, ocean)
                t = self.world.temp[y][x]
                tf = self._temp_fit(sp, t)
                nut = self.world.nut[y][x]
                ice = self.world.ice_tile[y][x]

                desert_bonus = 1.0
                if sp.name == "Desert Shrub":
                    desert_bonus = 0.85 + 0.45*(1.0 - nut)

                grow = 0.10 * tf * hf * (0.35 + 0.65*nut) * desert_bonus
                grow *= (1.0 - 0.85*ice)

                cur = grid[y][x]
                carry = PLANT_CAP_PER_TILE * (0.50 + 0.50*nut)
                grow *= clamp(1.0 - cur / max(1e-6, carry), 0.0, 1.0)

                death = 0.055 * (1.0 - tf*hf) + 0.05*ice
                if hf < 0.40:
                    death += 0.07

                grid[y][x] = clamp(cur + grow - death, 0.0, carry)

            spread_chance = 0.10 + 0.30*sp.seed_spread
            for _ in range(1200):
                x = self.rng.randrange(MAP_W)
                y = self.rng.randrange(MAP_H)
                cur = grid[y][x]
                if cur < 0.55:
                    continue
                if self.rng.random() > spread_chance:
                    continue
                dx = self.rng.choice([-1, 0, 1])
                dy = self.rng.choice([-1, 0, 1])
                nx = (x + dx) % MAP_W
                ny = (y + dy) % MAP_H
                ocean = self.world.is_ocean(nx, ny)
                hf = self._habitat_fit(sp, ocean)
                tf = self._temp_fit(sp, self.world.temp[ny][nx])
                if hf*tf < 0.35:
                    continue
                grid[ny][nx] = clamp(grid[ny][nx] + 0.18*sp.seed_spread, 0.0, PLANT_CAP_PER_TILE)

            long_prob = 0.0013 + 0.0026*self.world.storminess
            if self.rng.random() < long_prob:
                for _ in range(22):
                    sx = self.rng.randrange(MAP_W)
                    sy = self.rng.randrange(MAP_H)
                    if grid[sy][sx] < 0.9:
                        continue
                    tx = self.rng.randrange(MAP_W)
                    ty = self.rng.randrange(MAP_H)
                    ocean = self.world.is_ocean(tx, ty)
                    hf = self._habitat_fit(sp, ocean)
                    tf = self._temp_fit(sp, self.world.temp[ty][tx])
                    if hf*tf < 0.45:
                        continue
                    grid[ty][tx] = clamp(grid[ty][tx] + 0.30, 0.0, PLANT_CAP_PER_TILE)

    def _step_animals(self):
        herb_by_tile = defaultdict(list)
        pred_by_tile = defaultdict(list)

        for idx, a in enumerate(self.animals):
            sp = self.species[a.sid]
            key = (a.x, a.y)
            if sp.kind == "pred":
                pred_by_tile[key].append(idx)
            else:
                herb_by_tile[key].append(idx)

        alive = [True]*len(self.animals)

        # 포식
        for (x, y), preds in pred_by_tile.items():
            victims = herb_by_tile.get((x, y), [])
            if not victims:
                continue
            for pidx in preds:
                if not alive[pidx]:
                    continue
                pred = self.animals[pidx]
                psp = self.species[pred.sid]
                if not victims:
                    break
                victims.sort(key=lambda vidx: self.animals[vidx].energy)
                vidx = victims.pop(0)
                if not alive[vidx]:
                    continue
                if self.world.o2 < 0.03:
                    continue  # 산소 너무 낮으면 포식 활동도 줄어듦
                if self.rng.random() < clamp(0.55 + 0.20*(psp.bite - 1.0), 0.35, 0.78):
                    alive[vidx] = False
                    pred.energy += 0.80

        new_animals = []
        for idx, a in enumerate(self.animals):
            if not alive[idx]:
                continue
            sp = self.species[a.sid]

            # 이동
            steps = 1 + (1 if self.rng.random() < sp.speed else 0)
            for _ in range(steps):
                best = None
                best_score = -1e9
                for _k in range(6):
                    dx = self.rng.choice([-1, 0, 1])
                    dy = self.rng.choice([-1, 0, 1])
                    nx = (a.x + dx) % MAP_W
                    ny = (a.y + dy) % MAP_H
                    ocean = self.world.is_ocean(nx, ny)
                    hf = self._habitat_fit(sp, ocean)
                    tf = self._temp_fit(sp, self.world.temp[ny][nx])
                    nut = self.world.nut[ny][nx]
                    score = 1.2*tf*hf + 0.25*nut - 0.18*self.world.ice_tile[ny][nx]
                    if score > best_score:
                        best_score = score
                        best = (nx, ny)
                if best is not None:
                    a.x, a.y = best

            # 장거리 이주(너무 잦으면 이상해서 살짝 낮춤)
            jump_prob = 0.0007 + 0.0014*self.world.storminess
            if self.rng.random() < jump_prob:
                a.x = self.rng.randrange(MAP_W)
                a.y = self.rng.randrange(MAP_H)

            ocean = self.world.is_ocean(a.x, a.y)
            hf = self._habitat_fit(sp, ocean)
            tf = self._temp_fit(sp, self.world.temp[a.y][a.x])
            ice = self.world.ice_tile[a.y][a.x]

            a.energy -= sp.metabolism + 0.02*ice + 0.03*(1.0 - hf) + 0.02*(1.0 - tf)

            # 초식 섭식
            if sp.kind == "herb":
                eat = 0.0
                for psp in self.species:
                    if psp.kind != "plant":
                        continue
                    bio = self.plant_bio[psp.sid][a.y][a.x]
                    if bio <= 0.01:
                        continue
                    tasty = self._temp_fit(psp, self.world.temp[a.y][a.x]) * self._habitat_fit(psp, ocean)
                    take = min(bio, 0.17 * sp.bite * (0.35 + 0.65*tasty))
                    if take > 0:
                        self.plant_bio[psp.sid][a.y][a.x] -= take
                        eat += take
                a.energy += 0.90 * eat

            # 산소 페널티(완화)
            o2_need = 0.16 if sp.kind == "pred" else 0.14
            if self.world.o2 < o2_need:
                a.energy -= 0.05 * (o2_need - self.world.o2)

            if a.energy <= 0.0:
                continue

            survive_prob = clamp(0.28 + 0.56*tf*hf - 0.32*ice, 0.06, 0.98)
            if self.rng.random() > survive_prob:
                continue

            new_animals.append(a)

            # 번식
            if a.energy > 1.70 and (tf*hf) > 0.55 and self.rng.random() < 0.26:
                a.energy *= 0.62
                new_animals.append(Animal(a.x, a.y, a.sid, energy=0.95))

        if len(new_animals) > MAX_ANIMALS:
            self.rng.shuffle(new_animals)
            new_animals = new_animals[:MAX_ANIMALS]

        self.animals = new_animals

    def species_counts(self):
        counts = defaultdict(int)
        for sp in self.species:
            if sp.kind == "plant":
                grid = self.plant_bio[sp.sid]
                c = 0
                for y in range(0, MAP_H, 2):
                    row = grid[y]
                    for x in range(0, MAP_W, 2):
                        if row[x] > PLANT_DRAW_THRESHOLD:
                            c += 1
                counts[sp.sid] = c
        for a in self.animals:
            counts[a.sid] += 1
        return counts

# ----------------------------
# 렌더/UI
# ----------------------------
def draw_map(screen, sim: Sim):
    for y in range(MAP_H):
        lat = abs((y / (MAP_H - 1)) * 2 - 1)
        for x in range(MAP_W):
            ocean = sim.world.is_ocean(x, y)
            t = sim.world.temp[y][x]
            n = sim.world.nut[y][x]
            ice = sim.world.ice_tile[y][x]

            if ocean:
                cold = (18, 55, 115)
                warm = (35, 120, 165)
                c = color_lerp(cold, warm, t)
            else:
                dry = (155, 135, 75)
                rich = (60, 150, 80)
                c = color_lerp(dry, rich, n)
                if t > 0.70 and n < 0.38:
                    c = color_lerp(c, (200, 185, 105), clamp((t - 0.70) / 0.20))

            polar_white = clamp((lat - 0.68) / 0.25) * 0.55
            c = color_lerp(c, (235, 235, 245), clamp(0.80*ice + polar_white))
            pygame.draw.rect(screen, c, (x*TILE, y*TILE, TILE, TILE))

    if sim.view_mode in (1, 3):
        for sp in sim.species:
            if sp.kind != "plant":
                continue
            grid = sim.plant_bio[sp.sid]
            col = sp.color
            for y in range(0, MAP_H, 2):
                row = grid[y]
                py = y*TILE + TILE//2
                for x in range(0, MAP_W, 2):
                    v = row[x]
                    if v > PLANT_DRAW_THRESHOLD:
                        px = x*TILE + TILE//2
                        k = clamp((v - PLANT_DRAW_THRESHOLD) / 1.2)
                        cc = color_lerp((40, 40, 40), col, 0.40 + 0.60*k)
                        screen.set_at((px, py), cc)

    if sim.view_mode in (2, 3):
        for a in sim.animals:
            sp = sim.species[a.sid]
            px = a.x*TILE + TILE//2
            py = a.y*TILE + TILE//2
            pygame.draw.circle(screen, sp.color, (px, py), 2)

def draw_series(screen, font, series, rect, color, y_min=None, y_max=None, label=""):
    rx, ry, rw, rh = rect
    pygame.draw.rect(screen, (28, 28, 35), rect)
    pygame.draw.rect(screen, (60, 60, 70), rect, 1)

    if label:
        screen.blit(font.render(label, True, (215, 215, 225)), (rx+6, ry+4))

    if len(series) < 2:
        return

    vals = list(series)
    if y_min is None: y_min = min(vals)
    if y_max is None: y_max = max(vals)
    if abs(y_max - y_min) < 1e-9:
        y_max = y_min + 1e-9

    pts = []
    for i, v in enumerate(vals):
        tt = i / (len(vals) - 1)
        px = rx + int(tt * (rw - 10)) + 5
        ny = (v - y_min) / (y_max - y_min)
        py = ry + rh - int(ny * (rh - 18)) - 6
        pts.append((px, py))
    pygame.draw.lines(screen, color, False, pts, 2)

def panel_layout(win_w, win_h):
    panel_x = MAP_PX_W
    panel_w = max(MIN_PANEL_W, win_w - panel_x)
    panel_h = win_h
    return panel_x, panel_w, panel_h

def draw_panel(screen, sim: Sim, font, win_w, win_h, speed, paused):
    x0, pw, ph = panel_layout(win_w, win_h)
    pygame.draw.rect(screen, (18, 18, 22), (x0, 0, pw, ph))

    def text(s, y, color=(235, 235, 240)):
        screen.blit(font.render(s, True, color), (x0+12, y))

    y = 10
    text(f"seed: {sim.world.seed}", y); y += 20
    text(f"time: {sim.world.t}", y); y += 20
    text(f"animals: {len(sim.animals)}", y); y += 20
    text(f"global temp: {sim.world.global_temp:.2f}", y); y += 20
    text(f"o2: {sim.world.o2:.2f}  co2: {sim.world.co2:.2f}", y); y += 20
    text(f"ice: {sim.world.ice:.2f}  aerosol: {sim.world.aerosol:.2f}", y); y += 20
    text(f"storminess: {sim.world.storminess:.2f}", y); y += 22

    if sim.event_timer > 0:
        text(f"EVENT: {sim.event_text}", y, (255, 210, 120)); y += 22

    text(f"speed: {speed}  |  {'paused' if paused else 'running'}", y, (210, 210, 220)); y += 22
    text("Space pause | R reset | +/- speed", y, (210, 210, 220)); y += 20
    text("View: V cycle | P plants | A animals | B both", y, (210, 210, 220)); y += 26

    gx = x0 + 12
    gw = pw - 24
    top = y + 8
    bottom_margin = 10
    available = max(0, ph - top - bottom_margin)

    graphs = [
        ("ANIMALS", sim.hist_pop_anim, (220,220,245), 0, max(50, max(sim.hist_pop_anim) if sim.hist_pop_anim else 50)),
        ("PLANTS(avg)", sim.hist_plant, (120,255,170), 0, 2.6),
        ("GLOBAL TEMP", sim.hist_temp, (255,170,120), 0, 1),
        ("O2", sim.hist_o2, (120,200,255), 0, 1),
        ("CO2", sim.hist_co2, (255,140,210), 0, 1),
        ("ICE", sim.hist_ice, (220,220,255), 0, 1),
    ]

    gap = 8
    n = len(graphs)
    min_h = 60
    max_graphs = min(n, max(1, available // (min_h + gap)))
    graphs = graphs[:max_graphs]
    n = len(graphs)

    if n > 0:
        h1 = max(min_h, (available - gap*(n-1)) // n)
        yy = top
        for label, series, col, ymin, ymax in graphs:
            draw_series(screen, font, series, (gx, yy, gw, h1), col, y_min=ymin, y_max=ymax, label=label)
            yy += h1 + gap

# ----------------------------
# main
# ----------------------------
def main():
    pygame.init()
    win_w = max(MIN_W, BASE_W)
    win_h = max(MIN_H, BASE_H)
    screen = pygame.display.set_mode((win_w, win_h), pygame.RESIZABLE)
    pygame.display.set_caption("Civ-style Earth + Evolution v4.2 (Climate Stability + Recolonization)")
    clock = pygame.time.Clock()
    font = pygame.font.SysFont("consolas", 18)

    sim = Sim(seed=None)
    paused = False
    speed = 2

    running = True
    while running:
        clock.tick(FPS)

        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                running = False

            elif e.type == pygame.VIDEORESIZE:
                win_w = max(MIN_W, e.w)
                win_h = max(MIN_H, e.h)
                screen = pygame.display.set_mode((win_w, win_h), pygame.RESIZABLE)

            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_SPACE:
                    paused = not paused
                elif e.key == pygame.K_r:
                    sim = Sim(seed=None)
                elif e.key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
                    speed = min(30, speed + 1)
                elif e.key in (pygame.K_MINUS, pygame.K_KP_MINUS):
                    speed = max(1, speed - 1)

                elif e.key == pygame.K_v:
                    sim.view_mode = 1 if sim.view_mode == 3 else sim.view_mode + 1
                elif e.key == pygame.K_p:
                    sim.view_mode = 1
                elif e.key == pygame.K_a:
                    sim.view_mode = 2
                elif e.key == pygame.K_b:
                    sim.view_mode = 3

        if not paused:
            for _ in range(speed):
                sim.step()

        draw_map(screen, sim)

        if win_h > MAP_PX_H:
            pygame.draw.rect(screen, (0,0,0), (0, MAP_PX_H, win_w, win_h - MAP_PX_H))

        draw_panel(screen, sim, font, win_w, win_h, speed, paused)
        pygame.display.flip()

    pygame.quit()

if __name__ == "__main__":
    main()