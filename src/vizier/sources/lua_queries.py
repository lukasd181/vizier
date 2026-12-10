"""Vizier's Lua queries, sent to the game over FireTuner (vizier.tuner).

Each build_* returns Lua source that prints pipe-delimited lines and ends
with the sentinel; each parse_* turns those lines into plain dicts. All of
these run in the InGame context (GameConnection.execute_write), which is
where the game's own UI code calls the same APIs. The identity, empire,
policy and production queries are adapted from civ6-mcp's (MIT, see NOTICE).

Fog rules applied here, at the source (fog.py re-applies them in Python):
  * tiles: only plots PlayersVisibility:IsRevealed; anything that can change
    after you last looked (improvement, owner, district, pillage, road) is
    only reported for plots you can currently see.
  * resources: only if Players[me]:GetResources():IsResourceVisible(hash),
    the same check the game's plot tooltip uses.
  * foreign units: only on plots PlayersVisibility:IsVisible.
  * camps: only on visible plots; the store remembers ones seen earlier.
  * rivals: only players we have met.

Every API name used here appears in the shipped UI Lua under
Civ6.app/Contents/Assets (see docs/game-data-evidence.md).
"""

from __future__ import annotations

from vizier.tuner import SENTINEL


def _lua_str_list(items: list[str]) -> str:
    return "{" + ",".join(f'"{s}"' for s in items) + "}"


_LUA_PRELUDE = """
local me = Game.GetLocalPlayer()
local pMe = Players[me]
local vis = PlayersVisibility[me]
local pDiplo = pMe:GetDiplomacy()
local pRes = pMe:GetResources()
local function clean(s) return (tostring(s or ""):gsub("|", "/")) end
local function resVisible(row)
    local ok, v = pcall(function() return pRes:IsResourceVisible(row.Hash) end)
    if ok then return v end
    if not row.PrereqTech then return true end
    local t = GameInfo.Technologies[row.PrereqTech]
    return t ~= nil and pMe:GetTechs():HasTech(t.Index)
end
local function isHostile(pid)
    if pid == me then return false end
    local p = Players[pid]
    if not p or not p:IsAlive() then return false end
    local okB, barb = pcall(function() return p:IsBarbarian() end)
    if okB and barb then return true end
    local okW, war = pcall(function() return pDiplo:IsAtWarWith(pid) end)
    return okW and war
end
"""


# ---------------------------------------------------------------------------
# Empire state (cities, units, camps, techs, rivals' visible victory facts)
# ---------------------------------------------------------------------------


def build_mentor_state_query(known_camps: list[tuple[int, int]] | None = None) -> str:
    """Cities, units, camps, techs, eras, research and districts — one round-trip.
    build_empire_query covers the overview, rivals, trade and policies.

    known_camps: camps remembered from earlier turns; for each one on a plot
    we can see now, prints CAMPGONE if it has been cleared.
    """
    camps = known_camps or []
    camp_list = "{" + ",".join(f"{{{x},{y}}}" for x, y in camps) + "}"
    return (
        _LUA_PRELUDE
        + """
local hashName = {}
for row in GameInfo.Units() do hashName[row.Hash] = row.UnitType end
for row in GameInfo.Buildings() do hashName[row.Hash] = row.BuildingType end
for row in GameInfo.Districts() do hashName[row.Hash] = row.DistrictType end
for row in GameInfo.Projects() do hashName[row.Hash] = row.ProjectType end

-- Government, faith, techs, civics
pcall(function()
    local g = GameInfo.Governments[pMe:GetCulture():GetCurrentGovernment()]
    print("GOV|" .. (g and g.GovernmentType or "NONE"))
end)
pcall(function() print("FAITHPT|" .. string.format("%.1f", pMe:GetReligion():GetFaithYield())) end)
local techs, civics = {}, {}
for row in GameInfo.Technologies() do
    if pMe:GetTechs():HasTech(row.Index) then table.insert(techs, row.TechnologyType) end
end
for row in GameInfo.Civics() do
    if pMe:GetCulture():HasCivic(row.Index) then table.insert(civics, row.CivicType) end
end
print("TECHS|" .. table.concat(techs, ";"))
print("CIVICS|" .. table.concat(civics, ";"))

-- Majors alive (the setup screen and World Rankings show this count)
local majors = 0
for i = 0, 62 do
    local p = Players[i]
    if p and p:IsMajor() and p:IsAlive() then majors = majors + 1 end
end
print("MAJORS|" .. majors)

-- Era: turns left and current age type, as ActionPanel_Expansion1.lua reads them
-- (GetNextEraCountdown() + 1 = turns remaining; 0 = no countdown running)
pcall(function()
    local eras = Game.GetEras()
    local age = "normal"
    if eras:HasHeroicGoldenAge(me) then age = "heroic"
    elseif eras:HasGoldenAge(me) then age = "golden"
    elseif eras:HasDarkAge(me) then age = "dark" end
    print("ERA|" .. (eras:GetNextEraCountdown() + 1) .. "|" .. age)
end)

-- Luxury copies held (for surplus / sell advice)
local lux = {}
for row in GameInfo.Resources() do
    if row.ResourceClassType == "RESOURCECLASS_LUXURY" then
        local okA, n = pcall(function() return pRes:GetResourceAmount(row.Index) end)
        if okA and n and n > 0 then table.insert(lux, row.ResourceType .. "=" .. n) end
    end
end
print("LUXHELD|" .. table.concat(lux, ";"))

-- Current research / civic and their eurekas (TechAndCivicSupport.lua / LaunchBar.lua)
local function boostFor(col, key)
    for b in GameInfo.Boosts() do
        if b[col] == key then return b end
    end
    return nil
end
pcall(function()
    local pT = pMe:GetTechs()
    local t = pT:GetResearchingTech()
    if t and t >= 0 then
        local row = GameInfo.Technologies[t]
        local b = boostFor("TechnologyType", row.TechnologyType)
        print("RESEARCH|tech|" .. row.TechnologyType .. "|" .. pT:GetResearchProgress(t) .. "|" .. pT:GetResearchCost(t)
            .. "|" .. (pT:HasBoostBeenTriggered(t) and "1" or "0") .. "|" .. (b and (b.Boost or 40) or 0)
            .. "|" .. (b and b.TriggerDescription and clean(Locale.Lookup(b.TriggerDescription)) or ""))
    end
end)
pcall(function()
    local pC = pMe:GetCulture()
    local c = pC:GetProgressingCivic()
    if c and c >= 0 then
        local row = GameInfo.Civics[c]
        local b = boostFor("CivicType", row.CivicType)
        print("RESEARCH|civic|" .. row.CivicType .. "|" .. pC:GetCulturalProgress(c) .. "|" .. pC:GetCultureCost(c)
            .. "|" .. (pC:HasBoostBeenTriggered(c) and "1" or "0") .. "|" .. (b and (b.Boost or 40) or 0)
            .. "|" .. (b and b.TriggerDescription and clean(Locale.Lookup(b.TriggerDescription)) or ""))
    end
end)

-- Governors (LaunchBar_Expansion1.lua) and pantheon
pcall(function()
    local pGovs = pMe:GetGovernors()
    local idle = 0
    for row in GameInfo.Governors() do
        if pGovs:HasGovernor(row.Hash) and pGovs:GetGovernor(row.Hash):GetAssignedCity() == nil then idle = idle + 1 end
    end
    print("GOVCAN|" .. (pGovs:CanAppoint() and "1" or "0") .. "|" .. (pGovs:CanPromote() and "1" or "0") .. "|" .. idle)
end)
pcall(function() print("PANTHEON|" .. ((pMe:GetReligion():GetPantheon() or -1) >= 0 and "1" or "0")) end)

-- Specialty districts unlocked but not placed in any city: their cost keeps
-- rising with tech/civic progress until one is placed (ProductionPanel.lua)
pcall(function()
    for row in GameInfo.Districts() do
        if row.RequiresPopulation and not row.CityCenter and row.DistrictType ~= "DISTRICT_WONDER" then
            local placed, canAt, cost = false, nil, 0
            for _, c in pMe:GetCities():Members() do
                local bq = c:GetBuildQueue()
                for _, d in c:GetDistricts():Members() do
                    local di = GameInfo.Districts[d:GetType()]
                    if di and (di.DistrictType == row.DistrictType) then placed = true end
                end
                if not placed and bq:HasBeenPlaced(row.Hash) then placed = true end
                if canAt == nil and bq:CanProduce(row.Hash, true) then
                    canAt = c
                    cost = bq:GetDistrictCost(row.Index)
                end
            end
            if canAt and not placed then
                print("DISTUNLOCK|" .. row.DistrictType .. "|" .. math.floor(cost) .. "|" .. clean(Locale.Lookup(canAt:GetName())))
            end
        end
    end
end)

-- Governor per city
local govCity = {}
pcall(function()
    local pGovs = pMe:GetGovernors()
    for row in GameInfo.Governors() do
        if pGovs:HasGovernor(row.Hash) then
            local g = pGovs:GetGovernor(row.Hash)
            local c = g:GetAssignedCity()
            if c and g:IsEstablished() then govCity[c:GetID()] = true end
        end
    end
end)

-- Visible hostile military units (for civilian-at-risk)
local hostiles = {}
for i = 0, 63 do
    if isHostile(i) then
        local units = Players[i]:GetUnits()
        if units then
            for _, u in units:Members() do
                local ux, uy = u:GetX(), u:GetY()
                if ux >= 0 and vis:IsVisible(ux, uy) then
                    local info = GameInfo.Units[u:GetType()]
                    if info and info.FormationClass ~= "FORMATION_CLASS_CIVILIAN" then
                        local who = (i == 63) and "Barbarian" or clean(Locale.Lookup(PlayerConfigurations[i]:GetCivilizationShortDescription()))
                        table.insert(hostiles, {x = ux, y = uy, desc = who .. " " .. info.UnitType})
                    end
                end
            end
        end
    end
end

-- Cities
local cityXY = {}
for _, c in pMe:GetCities():Members() do
    local ok, err = pcall(function()
        local g = c:GetGrowth()
        local loy, loyPT = 100, 0
        pcall(function()
            local ci = c:GetCulturalIdentity()
            loy = ci:GetLoyalty()
            loyPT = ci:GetLoyaltyPerTurn()
        end)
        local bq = c:GetBuildQueue()
        local h = bq:GetCurrentProductionTypeHash()
        local building = "NONE"
        local turnsLeft = 0
        if h and h ~= 0 then
            building = hashName[h] or "UNKNOWN"
            turnsLeft = bq:GetTurnsLeft()
        end
        local dists, specialty = {}, 0
        for _, d in c:GetDistricts():Members() do
            local info = GameInfo.Districts[d:GetType()]
            if info and d:IsComplete() then
                table.insert(dists, info.DistrictType)
                if info.RequiresPopulation and not info.CityCenter then specialty = specialty + 1 end
            end
        end
        local blds = {}
        local pBld = c:GetBuildings()
        for row in GameInfo.Buildings() do
            if pBld:HasBuilding(row.Index) then table.insert(blds, row.BuildingType) end
        end
        local garrison = "0"
        local at = Map.GetUnitsAt(c:GetX(), c:GetY())
        if at then
            for gu in at:Units() do
                if gu:GetOwner() == me then
                    local gi = GameInfo.Units[gu:GetType()]
                    if gi and (gi.FormationClass == "FORMATION_CLASS_LAND_COMBAT" or gi.FormationClass == "FORMATION_CLASS_NAVAL_COMBAT") then garrison = "1" end
                end
            end
        end
        table.insert(cityXY, {x = c:GetX(), y = c:GetY()})
        print("CITY|" .. c:GetID() .. "|" .. clean(Locale.Lookup(c:GetName())) .. "|" .. c:GetX() .. "|" .. c:GetY()
            .. "|" .. c:GetPopulation() .. "|" .. g:GetAmenities() .. "|" .. g:GetAmenitiesNeeded()
            .. "|" .. string.format("%.1f", g:GetHousing()) .. "|" .. string.format("%.1f|%.1f", loy, loyPT)
            .. "|" .. string.format("%.1f", c:GetYield(1)) .. "|" .. building .. "|" .. turnsLeft
            .. "|" .. specialty .. "|" .. (govCity[c:GetID()] and "1" or "0") .. "|" .. (c:IsCapital() and "1" or "0")
            .. "|" .. garrison .. "|" .. table.concat(dists, ";") .. "|" .. table.concat(blds, ";"))
    end)
    if not ok then print("WARN|city " .. tostring(c:GetID()) .. ": " .. clean(err)) end
end

-- Own units
for _, u in pMe:GetUnits():Members() do
    pcall(function()
        local info = GameInfo.Units[u:GetType()]
        if not info then return end
        local ux, uy = u:GetX(), u:GetY()
        if ux < 0 then return end
        local civ = info.FormationClass == "FORMATION_CLASS_CIVILIAN" and "1" or "0"
        local recon = info.PromotionClass == "PROMOTION_CLASS_RECON" and "1" or "0"
        local best, bestDesc = -1, ""
        for _, hst in ipairs(hostiles) do
            local d = Map.GetPlotDistance(ux, uy, hst.x, hst.y)
            if d <= 3 and (best < 0 or d < best) then best, bestDesc = d, hst.desc end
        end
        local hp = u:GetMaxDamage() - u:GetDamage()
        print("UNIT|" .. u:GetID() .. "|" .. info.UnitType .. "|" .. ux .. "|" .. uy .. "|"
            .. string.format("%.1f", u:GetMovesRemaining()) .. "|" .. hp .. "|" .. civ .. "|" .. recon
            .. "|" .. best .. "|" .. bestDesc)
    end)
end

-- Barbarian camps on plots we can see right now
local campIdx = GameInfo.Improvements["IMPROVEMENT_BARBARIAN_CAMP"]
campIdx = campIdx and campIdx.Index or -1
local function nearestCity(x, y)
    local best = 999
    for _, cxy in ipairs(cityXY) do
        local d = Map.GetPlotDistance(x, y, cxy.x, cxy.y)
        if d < best then best = d end
    end
    return best
end
if campIdx >= 0 then
    for idx = 0, Map.GetPlotCount() - 1 do
        if vis:IsVisible(idx) then
            local plot = Map.GetPlotByIndex(idx)
            if plot:GetImprovementType() == campIdx then
                print("CAMPSEEN|" .. plot:GetX() .. "|" .. plot:GetY() .. "|" .. nearestCity(plot:GetX(), plot:GetY()))
            end
        end
    end
    for _, kc in ipairs("""
        + camp_list
        + """) do
        local plot = Map.GetPlot(kc[1], kc[2])
        if plot and vis:IsVisible(plot:GetIndex()) and plot:GetImprovementType() ~= campIdx then
            print("CAMPGONE|" .. kc[1] .. "|" .. kc[2])
        end
    end
end

-- Met rivals: religion and culture facts the World Rankings screen shows
local relFounder = {}
for i = 0, 62 do
    local p = Players[i]
    if p and p:IsMajor() and p:IsAlive() then
        local r = p:GetReligion():GetReligionTypeCreated()
        if r and r >= 0 then relFounder[r] = i end
    end
end
local relCount = {}
for i = 0, 62 do
    local p = Players[i]
    if p and p:IsMajor() and p:IsAlive() then
        local maj = p:GetReligion():GetReligionInMajorityOfCities()
        if maj and maj >= 0 then relCount[maj] = (relCount[maj] or 0) + 1 end
    end
end
for r, founder in pairs(relFounder) do
    if founder ~= me and pDiplo:HasMet(founder) then
        local row = GameInfo.Religions[r]
        local nm = row and clean(Locale.Lookup(row.Name)) or "Unknown"
        print("REL|" .. founder .. "|" .. nm .. "|" .. (relCount[r] or 0))
    end
end
local pCulMe = pMe:GetCulture()
for i = 0, 62 do
    local p = Players[i]
    if i ~= me and p and p:IsMajor() and p:IsAlive() and pDiplo:HasMet(i) then
        pcall(function()
            local pc = p:GetCulture()
            local dom = 0
            for j = 0, 62 do
                local q = Players[j]
                if j ~= i and q and q:IsMajor() and q:IsAlive() and (j == me or pDiplo:HasMet(j)) then
                    if pc:IsDominantOver(j) then dom = dom + 1 end
                end
            end
            print("CULT|" .. i .. "|" .. dom .. "|" .. pc:GetTouristsFrom(me) .. "|" .. pCulMe:GetStaycationers())
        end)
    end
end
print("{SENTINEL}")
""".replace("{SENTINEL}", SENTINEL)
    )


def parse_mentor_state(lines: list[str]) -> dict:
    out: dict = {
        "government": "",
        "faith_per_turn": 0.0,
        "techs": set(),
        "civics": set(),
        "alive_majors": 0,
        "cities": [],
        "units": [],
        "camps_seen": [],
        "camps_gone": [],
        "religion": {},  # pid -> (name, civs_converted)
        "culture": {},  # pid -> (civs_dominated, their_tourists_from_us, our_staycationers)
        "warnings": [],
        "era_countdown": 0,
        "age": "",
        "luxuries": {},
        "research": {},  # "tech" / "civic" -> {item, progress, cost, boosted, boost_pct, trigger}
        "governors": {},
        "has_pantheon": False,
        "unplaced_districts": [],
    }
    for line in lines:
        p = line.split("|")
        tag = p[0]
        try:
            if tag == "ERA":
                out["era_countdown"] = max(0, int(p[1]))
                out["age"] = p[2]
            elif tag == "RESEARCH" and len(p) >= 8:
                out["research"][p[1]] = {
                    "item": p[2],
                    "progress": float(p[3]),
                    "cost": float(p[4]),
                    "boosted": p[5] == "1",
                    "boost_pct": int(float(p[6])),
                    "trigger": p[7],
                }
            elif tag == "GOVCAN":
                out["governors"] = {"can_appoint": p[1] == "1", "can_promote": p[2] == "1", "unassigned": int(p[3])}
            elif tag == "PANTHEON":
                out["has_pantheon"] = p[1] == "1"
            elif tag == "DISTUNLOCK":
                out["unplaced_districts"].append({"district": p[1], "cost": int(p[2]), "city": p[3]})
            elif tag == "LUXHELD":
                for item in p[1].split(";"):
                    if "=" in item:
                        k, v = item.split("=", 1)
                        out["luxuries"][k] = int(v)
            elif tag == "GOV":
                out["government"] = p[1]
            elif tag == "FAITHPT":
                out["faith_per_turn"] = float(p[1])
            elif tag == "TECHS":
                out["techs"] = {t for t in p[1].split(";") if t}
            elif tag == "CIVICS":
                out["civics"] = {t for t in p[1].split(";") if t}
            elif tag == "MAJORS":
                out["alive_majors"] = int(p[1])
            elif tag == "CITY" and len(p) >= 20:
                out["cities"].append(
                    {
                        "city_id": int(p[1]),
                        "name": p[2],
                        "x": int(p[3]),
                        "y": int(p[4]),
                        "population": int(p[5]),
                        "amenities": int(float(p[6])),
                        "amenities_needed": int(float(p[7])),
                        "housing": float(p[8]),
                        "loyalty": float(p[9]),
                        "loyalty_per_turn": float(p[10]),
                        "production": float(p[11]),
                        "currently_building": p[12],
                        "production_turns_left": int(p[13]),
                        "specialty_districts": int(p[14]),
                        "has_governor": p[15] == "1",
                        "is_capital": p[16] == "1",
                        "has_garrison": p[17] == "1",
                        "districts": [d for d in p[18].split(";") if d],
                        "buildings": [b for b in p[19].split(";") if b],
                    }
                )
            elif tag == "UNIT" and len(p) >= 11:
                dist = int(p[9])
                out["units"].append(
                    {
                        "unit_id": int(p[1]),
                        "unit_type": p[2],
                        "x": int(p[3]),
                        "y": int(p[4]),
                        "moves_remaining": float(p[5]),
                        "health": int(p[6]),
                        "is_civilian": p[7] == "1",
                        "is_recon": p[8] == "1",
                        "threat_distance": dist if dist >= 0 else None,
                        "threat_desc": p[10],
                    }
                )
            elif tag == "CAMPSEEN":
                out["camps_seen"].append((int(p[1]), int(p[2]), int(p[3])))
            elif tag == "CAMPGONE":
                out["camps_gone"].append((int(p[1]), int(p[2])))
            elif tag == "REL":
                out["religion"][int(p[1])] = (p[2], int(p[3]))
            elif tag == "CULT":
                out["culture"][int(p[1])] = (int(p[2]), int(p[3]), int(p[4]))
            elif tag == "WARN":
                out["warnings"].append(p[1])
        except (ValueError, IndexError):
            out["warnings"].append(f"unparsed: {line[:120]}")
    return out


# ---------------------------------------------------------------------------
# Tiles
# ---------------------------------------------------------------------------

TILE_SCOPES = ("area", "city", "empire", "revealed")


def build_tiles_query(
    scope: str,
    x: int = 0,
    y: int = 0,
    radius: int = 2,
    city_id: int = -1,
    resource: str = "",
    improvement: str = "",
) -> str:
    """Revealed plots in a scope, optionally narrowed by resource/improvement.

    scope: area (x, y, radius) | city (its purchased plots) | empire (plots we
    own) | revealed (every revealed plot — use with a resource/improvement
    filter, the output is otherwise very large).
    """
    if scope not in TILE_SCOPES:
        raise ValueError(f"scope must be one of {TILE_SCOPES}")
    return (
        _LUA_PRELUDE
        + f"""
local scope, cx, cy, r, cityId = "{scope}", {x}, {y}, {radius}, {city_id}
local wantRes, wantImp = "{resource}", "{improvement}"
local plots = {{}}
if scope == "area" then
    for dy = -r, r do for dx = -r, r do
        local plot = Map.GetPlot(cx + dx, cy + dy)
        if plot and Map.GetPlotDistance(cx, cy, plot:GetX(), plot:GetY()) <= r then table.insert(plots, plot:GetIndex()) end
    end end
elseif scope == "city" then
    local c = CityManager.GetCity(me, cityId % 65536)
    if c == nil then print("ERR:CITY_NOT_FOUND"); print("{SENTINEL}"); return end
    for _, idx in ipairs(Map.GetCityPlots():GetPurchasedPlots(c)) do table.insert(plots, idx) end
else
    for idx = 0, Map.GetPlotCount() - 1 do
        local plot = Map.GetPlotByIndex(idx)
        if scope == "revealed" or plot:GetOwner() == me then table.insert(plots, idx) end
    end
end
for _, idx in ipairs(plots) do
    if vis:IsRevealed(idx) then
        local plot = Map.GetPlotByIndex(idx)
        local visible = vis:IsVisible(idx)
        local terrain = GameInfo.Terrains[plot:GetTerrainType()].TerrainType
        local res, resClass = "", ""
        local ri = plot:GetResourceType()
        if ri >= 0 then
            local row = GameInfo.Resources[ri]
            if row and resVisible(row) then res, resClass = row.ResourceType, (row.ResourceClassType or "") end
        end
        local feature, imp, pill, dist, ownerId, ownerName, cityOf, worked, road, appeal = "", "", "0", "", -1, "", -1, "0", "0", ""
        -- Woods, appeal and rivers: the game's own tooltip shows these on any
        -- revealed plot (PlotToolTip.lua checks IsRevealed only), so Vizier does too.
        local fi = plot:GetFeatureType()
        if fi >= 0 then feature = GameInfo.Features[fi].FeatureType end
        pcall(function() appeal = tostring(plot:GetAppeal()) end)
        local river = "0"
        pcall(function() if plot:IsRiver() then river = "1" end end)
        if visible then
            local ii = plot:GetImprovementType()
            if ii >= 0 then
                imp = GameInfo.Improvements[ii].ImprovementType
                if plot:IsImprovementPillaged() then pill = "1" end
            end
            local di = plot:GetDistrictType()
            if di >= 0 then dist = GameInfo.Districts[di].DistrictType end
            ownerId = plot:GetOwner()
            if ownerId == me then ownerName = "me"
            elseif ownerId >= 0 and pDiplo:HasMet(ownerId) then
                ownerName = clean(Locale.Lookup(PlayerConfigurations[ownerId]:GetCivilizationShortDescription()))
            elseif ownerId >= 0 then ownerName = "unmet" end
            if ownerId == me then
                pcall(function()
                    local oc = Cities.GetPlotPurchaseCity(plot)
                    if oc then cityOf = oc:GetID() end
                end)
                pcall(function() if plot:GetWorkerCount() > 0 then worked = "1" end end)
            end
            pcall(function() if plot:GetRouteType() >= 0 then road = "1" end end)
        end
        local keep = true
        if wantRes ~= "" and res ~= wantRes then keep = false end
        if wantImp ~= "" and imp ~= wantImp then keep = false end
        if keep then
            print("TILE|" .. plot:GetX() .. "|" .. plot:GetY() .. "|" .. (visible and "1" or "0") .. "|" .. terrain
                .. "|" .. feature .. "|" .. res .. "|" .. resClass .. "|" .. imp .. "|" .. pill .. "|" .. dist
                .. "|" .. ownerId .. "|" .. ownerName .. "|" .. cityOf .. "|" .. worked .. "|" .. road .. "|" .. appeal .. "|" .. river)
        end
    end
end
print("{SENTINEL}")
"""
    )


def parse_tiles(lines: list[str]) -> list[dict]:
    rows: list[dict] = []
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        if p[0] != "TILE" or len(p) < 17:
            continue
        rows.append(
            {
                "x": int(p[1]),
                "y": int(p[2]),
                "revealed": True,  # the query only emits revealed plots
                "visible": p[3] == "1",
                "terrain": p[4],
                "feature": p[5],
                "resource": p[6],
                "resource_class": p[7].replace("RESOURCECLASS_", "").lower(),
                "resource_visible": bool(p[6]),
                "improvement": p[8],
                "pillaged": p[9] == "1",
                "district": p[10],
                "owner_id": int(p[11]),
                "owner": p[12],
                "city_id": int(p[13]),
                "worked": p[14] == "1",
                "has_road": p[15] == "1",
                "appeal": int(p[16]) if p[16] not in ("", "nil") else None,
                "river": len(p) > 17 and p[17] == "1",
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Amenities, loyalty, housing breakdowns (the city panel's own numbers)
# ---------------------------------------------------------------------------

AMENITY_SOURCES = (
    "Luxuries",
    "Entertainment",
    "Districts",
    "Civics",
    "GreatPeople",
    "CityStates",
    "Religion",
    "NationalParks",
    "NaturalWonders",
    "StartingEra",
    "Improvements",
    "Governors",
    "Traits",
)


def build_city_needs_query(city_id: int) -> str:
    """Amenity, housing and loyalty breakdown for one city, plus the facts the
    fix-it options need: our luxury holdings, unimproved luxury plots and the
    nearest builder to each, and the loyalty pressure breakdown."""
    getters = "\n".join(
        f'pcall(function() print("ASRC|{s}|" .. g:GetAmenitiesFrom{s}()) end)'
        for s in AMENITY_SOURCES
    )
    housing = "\n".join(
        f'pcall(function() print("HSRC|{s}|" .. string.format("%.1f", g:GetHousingFrom{s}())) end)'
        for s in (
            "Buildings",
            "Civics",
            "Districts",
            "GreatPeople",
            "GreatWorks",
            "Improvements",
            "StartingEra",
            "Water",
        )
    )
    return (
        _LUA_PRELUDE
        + f"""
local c = CityManager.GetCity(me, {city_id} % 65536)
if c == nil then print("ERR:CITY_NOT_FOUND"); print("{SENTINEL}"); return end
local g = c:GetGrowth()
print("AMEN|" .. g:GetAmenities() .. "|" .. g:GetAmenitiesNeeded() .. "|" .. c:GetPopulation() .. "|" .. string.format("%.1f", g:GetHousing()))
{getters}
pcall(function() print("ALOST|WarWeariness|" .. g:GetAmenitiesLostFromWarWeariness()) end)
pcall(function() print("ALOST|Bankruptcy|" .. g:GetAmenitiesLostFromBankruptcy()) end)
{housing}

-- Luxury types we hold (copies), and unimproved luxury plots in our borders
for row in GameInfo.Resources() do
    if row.ResourceClassType == "RESOURCECLASS_LUXURY" then
        local n = 0
        pcall(function() n = pRes:GetResourceAmount(row.Index) end)
        if n > 0 then print("LUX|" .. row.ResourceType .. "|" .. n) end
    end
end
local builders = {{}}
for _, u in pMe:GetUnits():Members() do
    local info = GameInfo.Units[u:GetType()]
    if info and info.UnitType == "UNIT_BUILDER" and u:GetX() >= 0 then
        local charges = 0
        pcall(function() charges = u:GetBuildCharges() end)
        if charges > 0 then table.insert(builders, {{id = u:GetID(), x = u:GetX(), y = u:GetY(), moves = info.BaseMoves or 2}}) end
    end
end
for idx = 0, Map.GetPlotCount() - 1 do
    local plot = Map.GetPlotByIndex(idx)
    if plot:GetOwner() == me then
        local ri = plot:GetResourceType()
        if ri >= 0 then
            local row = GameInfo.Resources[ri]
            if row and row.ResourceClassType == "RESOURCECLASS_LUXURY" and resVisible(row)
               and (plot:GetImprovementType() < 0 or plot:IsImprovementPillaged()) and plot:GetDistrictType() < 0 then
                local bestD, bestId, bestMoves = -1, -1, 2
                for _, b in ipairs(builders) do
                    local d = Map.GetPlotDistance(b.x, b.y, plot:GetX(), plot:GetY())
                    if bestD < 0 or d < bestD then bestD, bestId, bestMoves = d, b.id, b.moves end
                end
                print("UNIMPLUX|" .. row.ResourceType .. "|" .. plot:GetX() .. "|" .. plot:GetY() .. "|"
                    .. (plot:IsImprovementPillaged() and "1" or "0") .. "|" .. bestId .. "|" .. bestD .. "|" .. bestMoves)
            end
        end
    end
end

-- Loyalty: the culture panel's breakdown
pcall(function()
    local ci = c:GetCulturalIdentity()
    print("LOY|" .. string.format("%.1f|%.1f", ci:GetLoyalty(), ci:GetLoyaltyPerTurn()) .. "|" .. ci:GetTurnsToConversion())
    for _, inner in ipairs(ci:GetIdentitySourcesDetailedBreakdown()) do
        local src, val = next(inner)
        print("LSRC|" .. clean(src) .. "|" .. string.format("%.1f", val))
    end
end)
local govHere, govAny = "0", "0"
pcall(function()
    local pGovs = pMe:GetGovernors()
    for row in GameInfo.Governors() do
        if pGovs:HasGovernor(row.Hash) then
            local gv = pGovs:GetGovernor(row.Hash)
            local ac = gv:GetAssignedCity()
            if ac and ac:GetID() == c:GetID() then govHere = "1" end
            if ac == nil then govAny = "1" end
        end
    end
end)
print("GOVS|" .. govHere .. "|" .. govAny)
print("{SENTINEL}")
"""
    )


def parse_city_needs(lines: list[str]) -> dict:
    out: dict = {
        "amenities": 0,
        "amenities_needed": 0,
        "population": 0,
        "housing": 0.0,
        "amenity_sources": {},
        "amenity_losses": {},
        "housing_sources": {},
        "luxuries_held": {},
        "unimproved_luxuries": [],
        "loyalty": None,
        "loyalty_per_turn": None,
        "turns_to_conversion": None,
        "loyalty_sources": [],
        "governor_here": False,
        "unassigned_governor": False,
    }
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            if p[0] == "AMEN":
                out["amenities"] = int(float(p[1]))
                out["amenities_needed"] = int(float(p[2]))
                out["population"] = int(p[3])
                out["housing"] = float(p[4])
            elif p[0] == "ASRC":
                out["amenity_sources"][p[1]] = int(float(p[2]))
            elif p[0] == "ALOST":
                out["amenity_losses"][p[1]] = int(float(p[2]))
            elif p[0] == "HSRC":
                out["housing_sources"][p[1]] = float(p[2])
            elif p[0] == "LUX":
                out["luxuries_held"][p[1]] = int(p[2])
            elif p[0] == "UNIMPLUX":
                out["unimproved_luxuries"].append(
                    {
                        "resource": p[1],
                        "x": int(p[2]),
                        "y": int(p[3]),
                        "pillaged": p[4] == "1",
                        "builder_id": int(p[5]),
                        "builder_distance": int(p[6]),
                        "builder_moves": int(p[7]),
                    }
                )
            elif p[0] == "LOY":
                out["loyalty"] = float(p[1])
                out["loyalty_per_turn"] = float(p[2])
                out["turns_to_conversion"] = int(p[3])
            elif p[0] == "LSRC":
                out["loyalty_sources"].append((p[1], float(p[2])))
            elif p[0] == "GOVS":
                out["governor_here"] = p[1] == "1"
                out["unassigned_governor"] = p[2] == "1"
        except (ValueError, IndexError):
            continue
    return out


# ---------------------------------------------------------------------------
# National parks — the engine's own rule check
# ---------------------------------------------------------------------------


def build_park_sites_query() -> str:
    """Plots where a Naturalist could designate a park right now.

    Uses Game.GetNationalParks():GetPossibleParkTiles(me), the same call the
    game's SelectedUnit_Expansion2.lua uses to highlight park plots, so the
    rule (shape, borders, appeal, no improvements/districts) is the engine's,
    not a reimplementation.
    """
    return (
        _LUA_PRELUDE
        + """
local ok, plots = pcall(function() return Game.GetNationalParks():GetPossibleParkTiles(me) end)
if not ok or plots == nil then print("ERR:NO_PARK_API"); print("{SENTINEL}"); return end
for _, idx in ipairs(plots) do
    if vis:IsRevealed(idx) then
        local plot = Map.GetPlotByIndex(idx)
        local appeal = ""
        pcall(function() appeal = tostring(plot:GetAppeal()) end)
        local cityName, cityId = "", -1
        pcall(function()
            local oc = Cities.GetPlotPurchaseCity(plot)
            if oc then cityName, cityId = clean(Locale.Lookup(oc:GetName())), oc:GetID() end
        end)
        print("PARK|" .. plot:GetX() .. "|" .. plot:GetY() .. "|" .. appeal .. "|" .. cityId .. "|" .. cityName)
    end
end
print("{SENTINEL}")
""".replace("{SENTINEL}", SENTINEL)
    )


def parse_park_sites(lines: list[str]) -> list[dict]:
    rows = []
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        if p[0] == "PARK" and len(p) >= 6:
            rows.append(
                {
                    "x": int(p[1]),
                    "y": int(p[2]),
                    "appeal": int(p[3]) if p[3] else None,
                    "city_id": int(p[4]),
                    "city": p[5],
                }
            )
    return rows


# ---------------------------------------------------------------------------
# In-game UI: highlights, pins, camera, alert panel
# ---------------------------------------------------------------------------

# The layers WorldInput.lua draws outside any modal lens: ToggleLayerOn, then
# SetLayerHexesArea (WorldInput.lua:2104-2105, 2444-2445). Each layer has its
# own built-in style, so "color" picks a layer rather than an RGB value.
# (Lens layers such as Hex_Coloring_Great_People or the appeal layer only draw
# while their lens is active, and the lens repaints them — a live test showed
# nothing on screen.)
HIGHLIGHT_LAYERS = {
    "green": "Hex_Coloring_Movement",
    "teal": "Hex_Coloring_Movement",
    "grey": "Hex_Coloring_Movement",
    "red": "Hex_Coloring_Attack",
}
_ALL_HIGHLIGHT_LAYERS = sorted(set(HIGHLIGHT_LAYERS.values()))


def _lua_clear_highlight_layers() -> str:
    return "\n".join(
        f'UILens.ToggleLayerOff(UILens.CreateLensLayerHash("{n}")); UILens.ClearLayerHexes(UILens.CreateLensLayerHash("{n}"))'
        for n in _ALL_HIGHLIGHT_LAYERS
    )


def build_highlight_query(
    tiles: list[tuple[int, int]],
    color: str = "green",
    look_at: bool = True,
) -> str:
    layer_name = HIGHLIGHT_LAYERS.get(color, HIGHLIGHT_LAYERS["green"])
    coords = "{" + ",".join(f"{{{x},{y}}}" for x, y in tiles) + "}"
    return f"""
local me = Game.GetLocalPlayer()
local idxs = {{}}
for _, xy in ipairs({coords}) do
    local plot = Map.GetPlot(xy[1], xy[2])
    if plot and PlayersVisibility[me]:IsRevealed(plot:GetIndex()) then table.insert(idxs, plot:GetIndex()) end
end
{_lua_clear_highlight_layers()}
if #idxs > 0 then
    local layer = UILens.CreateLensLayerHash("{layer_name}")
    UILens.ToggleLayerOn(layer)
    UILens.SetLayerHexesArea(layer, me, idxs)
end
ExposedMembers.Vizier_Highlight = true
{"if #idxs > 0 then local p = Map.GetPlotByIndex(idxs[1]); UI.LookAtPlot(p:GetX(), p:GetY()) end" if look_at else ""}
print("HIGHLIGHTED|" .. #idxs)
print("{SENTINEL}")
"""


def build_clear_highlights_query() -> str:
    return f"""
{_lua_clear_highlight_layers()}
ExposedMembers.Vizier_Highlight = nil
print("CLEARED")
print("{SENTINEL}")
"""


PIN_PREFIX = "[Vizier] "


def icon_candidates(icon: str) -> list[str]:
    """'commercial hub' → DISTRICT_COMMERCIAL_HUB, IMPROVEMENT_…, BUILDING_…, UNIT_…;
    a full type name is tried as given."""
    t = icon.strip().upper().replace(" ", "_").replace("-", "_")
    if not t:
        return []
    if t.split("_", 1)[0] in ("DISTRICT", "IMPROVEMENT", "BUILDING", "UNIT"):
        return [t]
    return [f"{p}_{t}" for p in ("DISTRICT", "IMPROVEMENT", "BUILDING", "UNIT")]


def build_add_pin_query(x: int, y: int, label: str, icon: str = "") -> str:
    """Create or update a map pin the way MapPinPopup.lua does (private pin).

    icon: a district/improvement/building/unit type or plain name. The icon
    name follows MapTacks.lua: "ICON_" .. DistrictType / BuildingType /
    UnitType, and Improvements.Icon for improvements. Prints the resolved
    type, or ICON_UNKNOWN if none matched (the pin is still placed).
    """
    safe = label.replace("\\", "").replace('"', "'")[:60]
    cands = _lua_str_list(icon_candidates(icon))
    return f"""
local me = Game.GetLocalPlayer()
local cfg = PlayerConfigurations[me]
local iconName, iconType = nil, ""
for _, t in ipairs({cands}) do
    if iconName == nil then
        if GameInfo.Districts[t] then iconName, iconType = "ICON_" .. t, t
        elseif GameInfo.Improvements[t] then iconName, iconType = GameInfo.Improvements[t].Icon, t
        elseif GameInfo.Buildings[t] then iconName, iconType = "ICON_" .. t, t
        elseif GameInfo.Units[t] then iconName, iconType = "ICON_" .. t, t end
    end
end
local pin = cfg:GetMapPin({x}, {y})
if pin == nil then print("ERR:PIN_FAILED"); print("{SENTINEL}"); return end
pin:SetName("{PIN_PREFIX}{safe}")
if iconName then pin:SetIconName(iconName) end
Network.BroadcastPlayerInfo()
print("PIN|" .. pin:GetID() .. "|" .. (iconType ~= "" and iconType or "{"ICON_UNKNOWN" if icon else ""}"))
print("{SENTINEL}")
"""


def build_clear_pins_query() -> str:
    """Delete only the pins Vizier placed (name starts with the prefix)."""
    return f"""
local me = Game.GetLocalPlayer()
local cfg = PlayerConfigurations[me]
local doomed = {{}}
local pins = cfg:GetMapPins()
if pins then
    for _, p in pairs(pins) do
        local n = p:GetName() or ""
        if string.sub(n, 1, {len(PIN_PREFIX)}) == "{PIN_PREFIX}" then table.insert(doomed, p:GetID()) end
    end
end
for _, id in ipairs(doomed) do cfg:DeleteMapPin(id) end
if #doomed > 0 then Network.BroadcastPlayerInfo() end
print("PINS_REMOVED|" .. #doomed)
print("{SENTINEL}")
"""


def build_push_alerts_query(turn: int, alerts: list[tuple[str, str, str]]) -> str:
    """Publish the top alerts to the VizierAlerts mod panel.

    ExposedMembers is shared across UI contexts; the mod reads it on
    Vizier_AlertsUpdated and on LocalPlayerTurnBegin. Harmless if the mod
    isn't installed.
    """

    def esc(s: str) -> str:
        return s.replace("\\", "").replace('"', "'").replace("\n", " ")[:160]

    items = ",".join(
        f'{{severity="{esc(sev)}", title="{esc(title)}", detail="{esc(detail)}"}}'
        for sev, title, detail in alerts
    )
    return f"""
ExposedMembers.Vizier = ExposedMembers.Vizier or {{}}
ExposedMembers.Vizier.turn = {turn}
ExposedMembers.Vizier.alerts = {{{items}}}
pcall(function() LuaEvents.Vizier_AlertsUpdated() end)
print("PUSHED|{len(alerts)}")
print("{SENTINEL}")
"""


def build_turn_seq_query() -> str:
    """Read the mod's turn-start counter (nil if the mod isn't running)."""
    return f"""
local seq = ExposedMembers.Vizier_TurnSeq
print("SEQ|" .. tostring(seq))
print("{SENTINEL}")
"""



# ---------------------------------------------------------------------------
# Identity, empire overview, rivals, trade, policies (adapted from civ6-mcp)
# ---------------------------------------------------------------------------


def build_identity_query() -> str:
    """(civ type, map seed): keys per-game storage so games never mix."""
    return f"""
local cfg = PlayerConfigurations[Game.GetLocalPlayer()]
print("GAMESEED|" .. cfg:GetCivilizationTypeName() .. "|" .. tostring(GameConfiguration.GetValue("GAME_SYNC_RANDOM_SEED")))
print("{SENTINEL}")
"""


def parse_identity(lines: list[str]) -> tuple[str, int]:
    for line in lines:
        if line.startswith("GAMESEED|"):
            _, civ, seed = line.split("|", 2)
            try:
                return civ.replace("CIVILIZATION_", "").lower(), int(float(seed))
            except ValueError:
                return civ.replace("CIVILIZATION_", "").lower(), 0
    return "unknown", 0


def build_empire_query() -> str:
    """Overview, met rivals' visible victory/diplomacy facts, trade and policies."""
    return (
        _LUA_PRELUDE
        + """
local cfg = PlayerConfigurations[me]
local tr = pMe:GetTreasury()
local cu = pMe:GetCulture()

-- Diplomatic favor per turn, as civ6-mcp estimates it: government tier,
-- alliance levels and suzerainties (the game exposes no direct getter).
local favorPT = 0
pcall(function()
    local g = GameInfo.Governments[cu:GetCurrentGovernment()]
    if g and g.Tier then favorPT = favorPT + math.max(1, tonumber(tostring(g.Tier):match("(%d+)$")) or 0) end
end)
for i = 0, 62 do
    local p = Players[i]
    if p and p:IsAlive() then
        if i ~= me and p:IsMajor() and pDiplo:HasMet(i) then
            pcall(function()
                if p:GetDiplomaticAI():GetDiplomaticStateIndex(me) == 0 then
                    favorPT = favorPT + (tonumber(pDiplo:GetAllianceLevel(i)) or 1)
                end
            end)
        end
        pcall(function()
            local inf = p:GetInfluence()
            if inf:CanReceiveInfluence() and inf:GetSuzerain() == me then favorPT = favorPT + 1 end
        end)
    end
end
-- Leader and civ type tell personas apart (both Teddys are "Teddy Roosevelt")
local leaderType, civType, eraIdx = "", "", -1
pcall(function() leaderType = cfg:GetLeaderTypeName() or "" end)
pcall(function() civType = cfg:GetCivilizationTypeName() or "" end)
pcall(function() eraIdx = Game.GetEras():GetCurrentEra() end)
print("OV|" .. Game.GetCurrentGameTurn() .. "|" .. me .. "|" .. clean(Locale.Lookup(cfg:GetCivilizationShortDescription()))
    .. "|" .. clean(Locale.Lookup(cfg:GetLeaderName())) .. "|" .. string.format("%.1f", tr:GetGoldBalance())
    .. "|" .. string.format("%.1f", tr:GetGoldYield() - tr:GetTotalMaintenance())
    .. "|" .. string.format("%.1f", pMe:GetTechs():GetScienceYield()) .. "|" .. string.format("%.1f", cu:GetCultureYield())
    .. "|" .. string.format("%.1f", pMe:GetReligion():GetFaithBalance()) .. "|" .. (pMe:GetFavor() or 0) .. "|" .. favorPT
    .. "|" .. leaderType .. "|" .. civType .. "|" .. eraIdx)

-- Land explored
local revLand, totalLand = 0, 0
for i = 0, Map.GetPlotCount() - 1 do
    local plot = Map.GetPlotByIndex(i)
    if not plot:IsWater() then
        totalLand = totalLand + 1
        if vis:IsRevealed(i) then revLand = revLand + 1 end
    end
end
print("EXPLORE|" .. revLand .. "|" .. totalLand)

-- Religion slots (counts every major — the game shows "X of Y founded")
local nMajors, nRel = 0, 0
for i = 0, 62 do
    local p = Players[i]
    if p and p:IsMajor() and p:IsAlive() then
        nMajors = nMajors + 1
        local r = p:GetReligion():GetReligionTypeCreated()
        if r and r >= 0 then
            nRel = nRel + 1
            if i == me then
                local row = GameInfo.Religions[r]
                print("OURREL|" .. (row and clean(Locale.Lookup(row.Name)) or "?"))
            end
        end
    end
end
print("RELSLOTS|" .. nRel .. "|" .. (math.floor(nMajors / 2) + 1))

-- Era score
pcall(function()
    local eras = Game.GetEras()
    local row = GameInfo.Eras[eras:GetCurrentEra()]
    print("ERASCORE|" .. (row and clean(Locale.Lookup(row.Name)) or "?") .. "|" .. eras:GetPlayerCurrentScore(me)
        .. "|" .. eras:GetPlayerDarkAgeThreshold(me) .. "|" .. eras:GetPlayerGoldenAgeThreshold(me))
end)

-- Difficulty, speed, victories
pcall(function()
    local h = cfg:GetHandicapTypeID()
    for d in GameInfo.Difficulties() do
        if GameConfiguration.MakeHash(d.DifficultyType) == h then print("DIFF|" .. clean(Locale.Lookup(d.Name))); break end
    end
end)
pcall(function()
    local gs = GameInfo.GameSpeeds[Game.GetGameSpeedType()]
    if gs then print("SPEED|" .. (gs.CostMultiplier or 100)) end
end)
local ven = {}
for _, vt in ipairs({"VICTORY_TECHNOLOGY", "VICTORY_CONQUEST", "VICTORY_CULTURE", "VICTORY_RELIGIOUS", "VICTORY_DIPLOMATIC", "VICTORY_SCORE"}) do
    local row = GameInfo.Victories[vt]
    if row then
        local ok, en = pcall(function() return Game.IsVictoryEnabled(row.Index) end)
        if ok and en then table.insert(ven, vt) end
    end
end
print("VENABLED|" .. table.concat(ven, ";"))

-- Our victory stats, then met rivals' (the World Rankings screen shows these)
local function stats(p)
    local st = p:GetStats()
    local mil, svp, sneed, dvp, tour = 0, 0, 0, 0, 0
    pcall(function() mil = st:GetMilitaryStrength() end)
    pcall(function() svp = st:GetScienceVictoryPoints() end)
    pcall(function() sneed = st:GetScienceVictoryPointsTotalNeeded() end)
    pcall(function() dvp = st:GetDiplomaticVictoryPoints() end)
    pcall(function() tour = st:GetTourism() end)
    return mil .. "|" .. svp .. "|" .. sneed .. "|" .. dvp .. "|" .. tour
end
print("ME|" .. stats(pMe))
local states = {"ALLIED", "DECLARED_FRIEND", "FRIENDLY", "NEUTRAL", "UNFRIENDLY", "DENOUNCED", "WAR"}
for i = 0, 62 do
    local p = Players[i]
    if i ~= me and p and p:IsMajor() and p:IsAlive() and pDiplo:HasMet(i) then
        pcall(function()
            local state = "UNKNOWN"
            pcall(function() state = states[p:GetDiplomaticAI():GetDiplomaticStateIndex(me) + 1] or "UNKNOWN" end)
            local acts = {}
            for _, a in ipairs({"DIPLOACTION_DECLARE_FRIENDSHIP", "DIPLOACTION_MAKE_ALLIANCE"}) do
                local ok, v = pcall(function() return pDiplo:IsDiplomaticActionValid(a, i, false) end)
                if ok and v then table.insert(acts, (a:gsub("DIPLOACTION_", ""))) end
            end
            local allied = "0"
            pcall(function() if pDiplo:GetAllianceType(i) >= 0 then allied = "1" end end)
            local nC = 0
            for _ in p:GetCities():Members() do nC = nC + 1 end
            print("RIVAL|" .. i .. "|" .. clean(Locale.Lookup(PlayerConfigurations[i]:GetCivilizationShortDescription()))
                .. "|" .. p:GetScore() .. "|" .. nC .. "|" .. stats(p)
                .. "|" .. (p:GetReligion():GetReligionTypeCreated() >= 0 and "1" or "0")
                .. "|" .. state .. "|" .. (pDiplo:IsAtWarWith(i) and "1" or "0")
                .. "|" .. (pDiplo:HasDelegationAt(i) and "1" or "0") .. "|" .. (pDiplo:HasEmbassyAt(i) and "1" or "0")
                .. "|" .. table.concat(acts, ";") .. "|" .. allied)
        end)
    end
end

-- Trade: capacity, active routes, and "ghost" routes whose trader is gone
pcall(function()
    local traders = {}
    for _, u in pMe:GetUnits():Members() do
        local info = GameInfo.Units[u:GetType()]
        if info and info.UnitType == "UNIT_TRADER" then traders[u:GetID()] = true end
    end
    local seen, active, ghosts = {}, 0, 0
    for _, c in pMe:GetCities():Members() do
        pcall(function()
            for _, r in ipairs(c:GetTrade():GetOutgoingRoutes() or {}) do
                local key = r.TraderUnitID .. "_" .. r.DestinationCityPlayer .. "_" .. r.DestinationCityID
                if not seen[key] then
                    seen[key] = true
                    if traders[r.TraderUnitID] then active = active + 1 else ghosts = ghosts + 1 end
                end
            end
        end)
    end
    print("TRADE|" .. pMe:GetTrade():GetOutgoingRouteCapacity() .. "|" .. active .. "|" .. ghosts)
end)
"""
        + _LUA_POLICIES
        + """
print("{SENTINEL}")
""".replace("{SENTINEL}", SENTINEL)
    )


# Slotted and slot-able policies (shared by the empire and policies queries).
_LUA_POLICIES = """
pcall(function()
    local cu = pMe:GetCulture()
    local n = cu:GetNumPolicySlots()
    local slotNames = {[0] = "SLOT_ECONOMIC", [1] = "SLOT_MILITARY", [2] = "SLOT_DIPLOMATIC", [3] = "SLOT_WILDCARD", [4] = "SLOT_WILDCARD"}
    for sIdx = 0, n - 1 do
        local pi = cu:GetSlotPolicy(sIdx)
        local pt = (pi and pi >= 0 and GameInfo.Policies[pi]) and GameInfo.Policies[pi].PolicyType or ""
        print("PSLOT|" .. sIdx .. "|" .. (slotNames[cu:GetSlotType(sIdx)] or "SLOT_OTHER") .. "|" .. pt)
    end
    for pol in GameInfo.Policies() do
        if cu:IsPolicyUnlocked(pol.Index) then
            for sIdx = 0, n - 1 do
                if cu:CanSlotPolicy(pol.Index, sIdx) then
                    print("PAVAIL|" .. pol.PolicyType .. "|" .. clean(Locale.Lookup(pol.Name)) .. "|" .. (pol.GovernmentSlotType or "SLOT_WILDCARD"))
                    break
                end
            end
        end
    end
end)
"""


def parse_empire(lines: list[str]) -> dict:
    out: dict = {
        "overview": {},
        "explored": (0, 0),
        "our_religion": "",
        "religions": (0, 0),
        "era": ("", 0, 0, 0),
        "difficulty": "",
        "speed_multiplier": 100,
        "enabled_victories": set(),
        "me": {},
        "rivals": [],
        "trade": (0, 0, 0),
        "policies": parse_policies(lines),
    }

    def stats(parts: list[str]) -> dict:
        return {
            "military_strength": int(float(parts[0])),
            "science_vp": int(float(parts[1])),
            "science_vp_needed": int(float(parts[2])),
            "diplomatic_vp": int(float(parts[3])),
            "tourism": int(float(parts[4])),
        }

    for line in lines:
        p = line.split("|")
        try:
            if p[0] == "OV" and len(p) >= 12:
                out["overview"] = {
                    "turn": int(p[1]),
                    "player_id": int(p[2]),
                    "civ": p[3],
                    "leader": p[4],
                    "gold": float(p[5]),
                    "gold_per_turn": float(p[6]),
                    "science_per_turn": float(p[7]),
                    "culture_per_turn": float(p[8]),
                    "faith": float(p[9]),
                    "favor": int(float(p[10])),
                    "favor_per_turn": int(float(p[11])),
                    "leader_type": p[12] if len(p) > 12 else "",
                    "civ_type": p[13] if len(p) > 13 else "",
                    "era_index": int(p[14]) if len(p) > 14 and p[14].lstrip("-").isdigit() else -1,
                }
            elif p[0] == "EXPLORE":
                out["explored"] = (int(p[1]), int(p[2]))
            elif p[0] == "OURREL":
                out["our_religion"] = p[1]
            elif p[0] == "RELSLOTS":
                out["religions"] = (int(p[1]), int(p[2]))
            elif p[0] == "ERASCORE":
                out["era"] = (p[1], int(p[2]), int(p[3]), int(p[4]))
            elif p[0] == "DIFF":
                out["difficulty"] = p[1]
            elif p[0] == "SPEED":
                out["speed_multiplier"] = int(float(p[1]))
            elif p[0] == "VENABLED":
                out["enabled_victories"] = {v for v in p[1].split(";") if v}
            elif p[0] == "ME" and len(p) >= 6:
                out["me"] = stats(p[1:6])
            elif p[0] == "RIVAL" and len(p) >= 17:
                acts = set(p[15].split(";")) if p[15] else set()
                out["rivals"].append(
                    {
                        "player_id": int(p[1]),
                        "name": p[2],
                        "score": int(float(p[3])),
                        "num_cities": int(p[4]),
                        **stats(p[5:10]),
                        "has_religion": p[10] == "1",
                        "diplomatic_state": p[11],
                        "at_war": p[12] == "1",
                        "we_have_delegation": p[13] == "1",
                        "we_have_embassy": p[14] == "1",
                        "can_declare_friendship": "DECLARE_FRIENDSHIP" in acts,
                        "can_form_alliance": "MAKE_ALLIANCE" in acts,
                        "is_friend": p[11] == "DECLARED_FRIEND",
                        "is_ally": p[16] == "1" or p[11] == "ALLIED",
                    }
                )
            elif p[0] == "TRADE":
                out["trade"] = (int(p[1]), int(p[2]), int(p[3]))
        except (ValueError, IndexError):
            continue
    return out


def build_policies_query() -> str:
    return _LUA_PRELUDE + _LUA_POLICIES + f'\nprint("{SENTINEL}")\n'


def parse_policies(lines: list[str]) -> dict:
    slots, available = [], []
    for line in lines:
        p = line.split("|")
        if p[0] == "PSLOT" and len(p) >= 4:
            slots.append({"slot_index": int(p[1]), "slot_type": p[2], "current_policy": p[3] or None})
        elif p[0] == "PAVAIL" and len(p) >= 4:
            available.append({"policy_type": p[1], "name": p[2], "slot_type": p[3]})
    return {"slots": slots, "available": available}


def build_production_query(city_id: int) -> str:
    """What a city can make now: production cost, turns and gold cost (-1 = can't buy)."""
    return (
        _LUA_PRELUDE
        + f"""
local c = CityManager.GetCity(me, {city_id} % 65536)
if c == nil then print("ERR:CITY_NOT_FOUND"); print("{SENTINEL}"); return end
local bq = c:GetBuildQueue()
local goldIdx = GameInfo.Yields["YIELD_GOLD"].Index
local cg = c:GetGold()
local function goldCost(hash, isUnit)
    local ok, v = pcall(function()
        if isUnit then return cg:GetPurchaseCost(goldIdx, hash, MilitaryFormationTypes.STANDARD_MILITARY_FORMATION) end
        return cg:GetPurchaseCost(goldIdx, hash, -1)
    end)
    if ok and v and v > 0 then return math.floor(v) end
    return -1
end
local function cost(row)
    local v = row.Cost or 0
    pcall(function() local x = bq:GetProductionCost(row.Hash); if x and x > 0 then v = math.floor(x) end end)
    return v
end
local function emit(cat, typ, row, gold)
    print("OPT|" .. cat .. "|" .. typ .. "|" .. cost(row) .. "|" .. bq:GetTurnsLeft(row.Hash) .. "|" .. gold)
end
for row in GameInfo.Units() do
    if bq:CanProduce(row.Hash, true) then emit("UNIT", row.UnitType, row, goldCost(row.Hash, true)) end
end
for row in GameInfo.Buildings() do
    if bq:CanProduce(row.Hash, true) then emit("BUILDING", row.BuildingType, row, row.IsWonder and -1 or goldCost(row.Hash, false)) end
end
for row in GameInfo.Districts() do
    if bq:CanProduce(row.Hash, true) then emit("DISTRICT", row.DistrictType, row, -1) end
end
for row in GameInfo.Projects() do
    if bq:CanProduce(row.Hash, true) then emit("PROJECT", row.ProjectType, row, -1) end
end
print("{SENTINEL}")
"""
    )


def parse_production(lines: list[str]) -> list[dict]:
    out = []
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        if p[0] == "OPT" and len(p) >= 6:
            try:
                out.append(
                    {
                        "category": p[1],
                        "item_name": p[2],
                        "cost": int(float(p[3])),
                        "turns": int(float(p[4])),
                        "gold_cost": int(float(p[5])),
                        "is_repair": False,
                    }
                )
            except ValueError:
                continue
    return out


# ---------------------------------------------------------------------------
# Settle spots
# ---------------------------------------------------------------------------


def build_settle_query(limit: int = 5, max_distance: int = 9) -> str:
    """Score revealed, legal city sites near the empire.

    Legality: Players[me]:GetCities():IsValidFoundLocation(x, y) when the
    context offers it, else the 4-tile city spacing rule (GlobalParameters
    CITY_MIN_RANGE = 3). Only revealed plots count, resources only if visible.
    The game's own recommendations (GetGrandStrategicAI():
    GetSettlementRecommendations, the settler icons in WorldViewIconsManager.lua)
    are flagged.
    """
    return (
        _LUA_PRELUDE
        + f"""
local LIMIT, MAXD = {limit}, {max_distance}
local anchors = {{}}
for _, c in pMe:GetCities():Members() do table.insert(anchors, {{x = c:GetX(), y = c:GetY()}}) end
if #anchors == 0 then
    for _, u in pMe:GetUnits():Members() do
        local info = GameInfo.Units[u:GetType()]
        if info and info.UnitType == "UNIT_SETTLER" and u:GetX() >= 0 then table.insert(anchors, {{x = u:GetX(), y = u:GetY()}}) end
    end
end
if #anchors == 0 then print("ERR:NO_CITY_OR_SETTLER"); print("{SENTINEL}"); return end

-- Every visible city (any owner) for spacing when IsValidFoundLocation isn't available
local seenCities = {{}}
for i = 0, 63 do
    local p = Players[i]
    if p and p:IsAlive() then
        for _, c in p:GetCities():Members() do
            if vis:IsRevealed(c:GetX(), c:GetY()) then table.insert(seenCities, {{x = c:GetX(), y = c:GetY()}}) end
        end
    end
end
local pCities = pMe:GetCities()
local function legal(plot)
    local ok, v = pcall(function() return pCities:IsValidFoundLocation(plot:GetX(), plot:GetY()) end)
    if ok and v ~= nil then return v end
    for _, c in ipairs(seenCities) do
        if Map.GetPlotDistance(plot:GetX(), plot:GetY(), c.x, c.y) < 4 then return false end
    end
    return true
end

local recommended = {{}}
pcall(function()
    for _, r in pairs(pMe:GetGrandStrategicAI():GetSettlementRecommendations(5)) do
        recommended[r.SettlingLocation] = true
    end
end)

-- Luxury types we already have: held copies, plus any in our borders even if
-- not improved yet (a second site with the same type adds no new amenity)
local luxSeen = {{}}
for row in GameInfo.Resources() do
    if row.ResourceClassType == "RESOURCECLASS_LUXURY" then
        local ok, n = pcall(function() return pRes:GetResourceAmount(row.Index) end)
        if ok and n and n > 0 then luxSeen[row.ResourceType] = true end
    end
end
for idx = 0, Map.GetPlotCount() - 1 do
    local plot = Map.GetPlotByIndex(idx)
    if plot:GetOwner() == me then
        local ri = plot:GetResourceType()
        local row = ri >= 0 and GameInfo.Resources[ri] or nil
        if row and row.ResourceClassType == "RESOURCECLASS_LUXURY" and resVisible(row) then luxSeen[row.ResourceType] = true end
    end
end
-- Campus adjacency per Adjacency_YieldChanges (verified with REA): mountain +1,
-- reef +2, geothermal fissure +2, jungle +1 per 2
local function featureType(q)
    local fi = q:GetFeatureType()
    return fi >= 0 and GameInfo.Features[fi] and GameInfo.Features[fi].FeatureType or ""
end
-- Bull Moose Teddy: Breathtaking tiles next to mountains or woods pay +2.
-- Settling clears woods and uses up the tile, so those are never the site.
local bullMoose = false
pcall(function() bullMoose = PlayerConfigurations[me]:GetLeaderTypeName() == "LEADER_T_ROOSEVELT" end)
local function appealOf(q)
    local ok, v = pcall(function() return q:GetAppeal() end)
    return (ok and v) or 0
end
local function nextToMountainOrWoods(q)
    for dir = 0, 5 do
        local n = Map.GetAdjacentPlot(q:GetX(), q:GetY(), dir)
        if n and (n:IsMountain() or featureType(n) == "FEATURE_FOREST") then return true end
    end
    return false
end
local function spoilsAppeal(p)
    return featureType(p) == "FEATURE_FOREST" or (appealOf(p) >= 4 and nextToMountainOrWoods(p))
end

local candidates = {{}}
for idx = 0, Map.GetPlotCount() - 1 do
    local plot = Map.GetPlotByIndex(idx)
    if vis:IsRevealed(idx) and not plot:IsWater() and not plot:IsMountain() and plot:GetOwner() < 0 then
        local px, py = plot:GetX(), plot:GetY()
        local near = 99
        for _, a in ipairs(anchors) do near = math.min(near, Map.GetPlotDistance(px, py, a.x, a.y)) end
        if near >= 3 and near <= MAXD and legal(plot) and not (bullMoose and spoilsAppeal(plot)) then
            local food, prod, lux, luxNew, strat, mountains, foreign, unrevealed = 0, 0, 0, 0, 0, 0, 0, 0
            local reefs, geo, jungle, breathtaking = 0, 0, 0, 0
            local luxNames = {{}}
            for dy = -2, 2 do for dx = -2, 2 do
                local q = Map.GetPlot(px + dx, py + dy)
                if q then
                    local d = Map.GetPlotDistance(px, py, q:GetX(), q:GetY())
                    if d >= 1 and d <= 2 then
                        if not vis:IsRevealed(q:GetIndex()) then
                            unrevealed = unrevealed + 1
                        else
                            local w = (d == 1) and 2 or 1
                            if not q:IsMountain() and appealOf(q) >= 4 and nextToMountainOrWoods(q) then
                                breathtaking = breathtaking + 1
                            end
                            if not q:IsMountain() then
                                food = food + w * q:GetYield(0)
                                prod = prod + w * q:GetYield(1)
                            end
                            if d == 1 then
                                if q:IsMountain() then mountains = mountains + 1 end
                                local ft = featureType(q)
                                if ft == "FEATURE_REEF" then reefs = reefs + 1
                                elseif ft == "FEATURE_GEOTHERMAL_FISSURE" then geo = geo + 1
                                elseif ft == "FEATURE_JUNGLE" then jungle = jungle + 1 end
                            end
                            if q:GetOwner() >= 0 and q:GetOwner() ~= me then foreign = foreign + 1 end
                            local ri = q:GetResourceType()
                            if ri >= 0 then
                                local row = GameInfo.Resources[ri]
                                if row and resVisible(row) then
                                    if row.ResourceClassType == "RESOURCECLASS_LUXURY" then
                                        lux = lux + 1
                                        if not luxSeen[row.ResourceType] then luxNew = luxNew + 1 end
                                        table.insert(luxNames, row.ResourceType)
                                    elseif row.ResourceClassType == "RESOURCECLASS_STRATEGIC" then
                                        strat = strat + 1
                                    end
                                end
                            end
                        end
                    end
                end
            end end
            local fresh = plot:IsFreshWater()
            local coast = plot:IsCoastalLand()
            local hills = plot:IsHills()
            local score = food + prod + (fresh and 12 or 0) + (coast and 4 or 0) + (hills and 4 or 0)
                + 8 * luxNew + 3 * (lux - luxNew) + 3 * strat + 2 * math.min(mountains + 2 * reefs + 2 * geo + math.floor(jungle / 2), 5)
                - 3 * foreign - 3 * math.max(0, near - 6) + (recommended[idx] and 5 or 0)
                + (bullMoose and 4 * breathtaking or 0)
            table.insert(candidates, {{x = px, y = py, score = score, food = food, prod = prod, fresh = fresh, coast = coast,
                hills = hills, lux = table.concat(luxNames, ";"), luxNew = luxNew, strat = strat, mountains = mountains,
                campus = mountains + 2 * reefs + 2 * geo + math.floor(jungle / 2), reefs = reefs,
                foreign = foreign, near = near, rec = recommended[idx] and true or false, unrevealed = unrevealed,
                siteFeature = featureType(plot), siteAppeal = appealOf(plot), breathtaking = breathtaking}})
        end
    end
end
table.sort(candidates, function(a, b) return a.score > b.score end)
-- Keep picks at least 4 tiles apart so the list offers real alternatives
local picked = {{}}
for _, c in ipairs(candidates) do
    if #picked >= LIMIT then break end
    local clash = false
    for _, p in ipairs(picked) do
        if Map.GetPlotDistance(c.x, c.y, p.x, p.y) < 4 then clash = true; break end
    end
    if not clash then table.insert(picked, c) end
end
for _, c in ipairs(picked) do
    print("SETTLE|" .. c.x .. "|" .. c.y .. "|" .. c.score .. "|" .. c.food .. "|" .. c.prod .. "|" .. (c.fresh and 1 or 0)
        .. "|" .. (c.coast and 1 or 0) .. "|" .. (c.hills and 1 or 0) .. "|" .. c.lux .. "|" .. c.luxNew .. "|" .. c.strat
        .. "|" .. c.mountains .. "|" .. c.foreign .. "|" .. c.near .. "|" .. (c.rec and 1 or 0) .. "|" .. c.unrevealed
        .. "|" .. c.campus .. "|" .. c.reefs .. "|" .. c.siteFeature .. "|" .. c.siteAppeal .. "|" .. c.breathtaking
        .. "|" .. (bullMoose and 1 or 0))
end
print("SETTLECOUNT|" .. #candidates)
print("{SENTINEL}")
"""
    )


def parse_settle(lines: list[str]) -> tuple[list[dict], int]:
    spots, total = [], 0
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError("No city or settler to plan from yet." if "NO_CITY" in line else line)
        p = line.split("|")
        try:
            if p[0] == "SETTLE" and len(p) >= 17:
                spots.append(
                    {
                        "x": int(p[1]),
                        "y": int(p[2]),
                        "score": int(float(p[3])),
                        "food": int(float(p[4])),
                        "production": int(float(p[5])),
                        "fresh_water": p[6] == "1",
                        "coastal": p[7] == "1",
                        "hills": p[8] == "1",
                        "luxuries": [r for r in p[9].split(";") if r],
                        "new_luxury_types": int(p[10]),
                        "strategics": int(p[11]),
                        "adjacent_mountains": int(p[12]),
                        "foreign_tiles": int(p[13]),
                        "distance": int(p[14]),
                        "game_recommends": p[15] == "1",
                        "unrevealed_nearby": int(p[16]),
                        "campus_adjacency": int(p[17]) if len(p) > 17 else int(p[12]),
                        "adjacent_reefs": int(p[18]) if len(p) > 18 else 0,
                        "site_feature": p[19] if len(p) > 19 else "",
                        "site_appeal": int(float(p[20])) if len(p) > 20 and p[20] else 0,
                        "breathtaking_nearby": int(p[21]) if len(p) > 21 else 0,
                        "bull_moose": len(p) > 22 and p[22] == "1",
                    }
                )
            elif p[0] == "SETTLECOUNT":
                total = int(p[1])
        except (ValueError, IndexError):
            continue
    return spots, total


# ---------------------------------------------------------------------------
# District planning: Industrial Zone + Aqueduct pairs, Government Plaza
# ---------------------------------------------------------------------------


# Shared by the district queries. Every placement and adjacency rule is read
# from the loaded ruleset (Districts, District_Adjacencies,
# Adjacency_YieldChanges, District_RequiredFeatures, District_ValidTerrains,
# DistrictReplaces), so mods and patches are respected.
_LUA_DISTRICT_HELPERS = """
local function yes(v) return v == true or v == 1 end
local function str(v) return (v ~= nil and v ~= "") and v or nil end
local function famOf(base)
    local f = { [base] = true }
    pcall(function()
        for row in GameInfo.DistrictReplaces() do
            if row.ReplacesDistrictType == base then f[row.CivUniqueDistrictType] = true end
        end
    end)
    return f
end

-- Adjacency rules: district type -> rows
local rules = {}
pcall(function()
    local byId = {}
    for r in GameInfo.Adjacency_YieldChanges() do byId[r.ID] = r end
    for da in GameInfo.District_Adjacencies() do
        local r = byId[da.YieldChangeId]
        if r then rules[da.DistrictType] = rules[da.DistrictType] or {}; table.insert(rules[da.DistrictType], r) end
    end
end)
-- What a district of type dtype gets from one adjacent district in family fam
local function bonusFrom(dtype, fam)
    for _, r in ipairs(rules[dtype] or {}) do
        if str(r.AdjacentDistrict) and fam[r.AdjacentDistrict] then return r.YieldChange or 0, r.YieldType end
    end
    return 0, nil
end
-- The yield a district's adjacency is about (Campus: science, Theater: culture...)
local function mainYield(dtype)
    local count, best, bestN = {}, nil, 0
    for _, r in ipairs(rules[dtype] or {}) do
        count[r.YieldType] = (count[r.YieldType] or 0) + 1
        if count[r.YieldType] > bestN then best, bestN = r.YieldType, count[r.YieldType] end
    end
    return best
end
-- Placement restrictions per district type
local reqFeatures, validTerrains = {}, {}
pcall(function()
    for r in GameInfo.District_RequiredFeatures() do
        reqFeatures[r.DistrictType] = reqFeatures[r.DistrictType] or {}; reqFeatures[r.DistrictType][r.FeatureType] = true
    end
end)
pcall(function()
    for r in GameInfo.District_ValidTerrains() do
        validTerrains[r.DistrictType] = validTerrains[r.DistrictType] or {}; validTerrains[r.DistrictType][r.TerrainType] = true
    end
end)

local function neighbours(plot)
    local out = {}
    for dir = 0, 5 do
        local q = Map.GetAdjacentPlot(plot:GetX(), plot:GetY(), dir)
        if q then table.insert(out, q) end
    end
    return out
end
local function myDistrict(q)
    if q:GetOwner() ~= me then return nil end
    local di = q:GetDistrictType()
    if di == nil or di < 0 then return nil end
    local row = GameInfo.Districts[di]
    return row and row.DistrictType or nil
end
local function isCityCentre(q)
    if not vis:IsRevealed(q:GetIndex()) then return false end
    local di = q:GetDistrictType()
    local row = di and di >= 0 and GameInfo.Districts[di] or nil
    return row ~= nil and yes(row.CityCenter)
end
local function rowName(tbl, i, key) if i == nil or i < 0 then return "" end local r = tbl[i]; return r and r[key] or "" end
local function improvementOf(q)
    if q:GetOwner() ~= me and not vis:IsVisible(q:GetIndex()) then return "" end
    return rowName(GameInfo.Improvements, q:GetImprovementType(), "ImprovementType")
end
local function resourceOf(q)
    if not vis:IsRevealed(q:GetIndex()) then return nil end
    local ri = q:GetResourceType()
    if ri == nil or ri < 0 then return nil end
    local r = GameInfo.Resources[ri]
    if r and resVisible(r) then return r end
    return nil
end
local function builtWonder(q)
    if q:GetOwner() ~= me and not vis:IsVisible(q:GetIndex()) then return false end
    local ok, w = pcall(function() return q:GetWonderType() end)
    return ok and w ~= nil and w >= 0
end
local function naturalWonder(q)
    if not vis:IsRevealed(q:GetIndex()) then return false end
    local fi = q:GetFeatureType()
    local f = fi and fi >= 0 and GameInfo.Features[fi] or nil
    return f ~= nil and yes(f.NaturalWonder)
end
local function isRiver(q)
    local ok, v = pcall(function() return q:IsRiver() end)
    return ok and v == true
end
local function freeTile(q, water)
    if q == nil or q:GetOwner() ~= me or (q:GetDistrictType() or -1) >= 0 or builtWonder(q) or naturalWonder(q) then return false end
    if water then return q:IsWater() end
    return not q:IsWater() and not q:IsMountain()
end

-- Adjacency the district would get on this plot: the engine's number when it
-- gives one, else the ruleset's rows applied to the revealed neighbours.
local function estimateAdj(plot, dtype, yieldType)
    local total = 0
    for _, r in ipairs(rules[dtype] or {}) do
        if r.YieldType == yieldType and not yes(r.Self) then
            local n = 0
            if yes(r.AdjacentRiver) then
                if isRiver(plot) then n = 1 end
            else
                for _, q in ipairs(neighbours(plot)) do
                    if vis:IsRevealed(q:GetIndex()) then
                        local dt = myDistrict(q)
                        local res = resourceOf(q)
                        local fi, ti = q:GetFeatureType(), q:GetTerrainType()
                        if (yes(r.OtherDistrictAdjacent) and dt ~= nil)
                            or (str(r.AdjacentDistrict) and dt == r.AdjacentDistrict)
                            or (str(r.AdjacentImprovement) and improvementOf(q) == r.AdjacentImprovement)
                            or (str(r.AdjacentFeature) and rowName(GameInfo.Features, fi, "FeatureType") == r.AdjacentFeature)
                            or (str(r.AdjacentTerrain) and rowName(GameInfo.Terrains, ti, "TerrainType") == r.AdjacentTerrain)
                            or (yes(r.AdjacentWonder) and builtWonder(q))
                            or (yes(r.AdjacentNaturalWonder) and naturalWonder(q))
                            or (yes(r.AdjacentSeaResource) and q:IsWater() and res ~= nil)
                            or (str(r.AdjacentResourceClass) and r.AdjacentResourceClass ~= "NO_RESOURCECLASS" and res and res.ResourceClassType == r.AdjacentResourceClass) then
                            n = n + 1
                        end
                    end
                end
            end
            local need = (r.TilesRequired and r.TilesRequired > 0) and r.TilesRequired or 1
            total = total + math.floor(n / need) * (r.YieldChange or 0)
        end
    end
    return total
end
local function adjacency(plot, pCity, dtype, yieldType)
    local d, y = GameInfo.Districts[dtype], GameInfo.Yields[yieldType or ""]
    if d and y then
        local ok, v = pcall(function() return plot:GetAdjacencyYield(me, pCity:GetID(), d.Index, y.Index) end)
        if ok and type(v) == "number" then return v, "engine" end
    end
    if not yieldType then return 0, "estimate" end
    return estimateAdj(plot, dtype, yieldType), "estimate"
end

local function unlocked(base)
    local d = GameInfo.Districts[base]
    if not d then return false end
    if str(d.PrereqTech) then
        local t = GameInfo.Technologies[d.PrereqTech]
        if not (t and pMe:GetTechs():HasTech(t.Index)) then return false end
    end
    if str(d.PrereqCivic) then
        local c = GameInfo.Civics[d.PrereqCivic]
        if not (c and pMe:GetCulture():HasCivic(c.Index)) then return false end
    end
    return true
end
local function prereqOf(base)
    local d = GameInfo.Districts[base]
    return d and (str(d.PrereqTech) or str(d.PrereqCivic)) or ""
end

local function enginePlots(pCity, dtype)
    local d = GameInfo.Districts[dtype]
    if not d then return nil end
    local ok, res = pcall(function()
        local t = {}
        t[CityOperationTypes.PARAM_DISTRICT_TYPE] = d.Hash
        return CityManager.GetOperationTargets(pCity, CityOperationTypes.BUILD, t)
    end)
    if not ok or res == nil or res[CityOperationResults.PLOTS] == nil then return nil end
    local out = {}
    for _, idx in ipairs(res[CityOperationResults.PLOTS]) do table.insert(out, Map.GetPlotByIndex(idx)) end
    if #out == 0 then return nil end
    return out
end
-- Placement rules for a district not unlocked yet, from its Districts row:
-- Coast + AdjacentToLand (Harbor, Water Park), NoAdjacentCity (Encampment,
-- Preserve), Aqueduct (next to the centre and a river/lake/oasis/mountain),
-- required features (Dam: floodplains) and valid terrains (Aerodrome, Spaceport:
-- flat). No district on a luxury or strategic resource.
local function estimateValid(q, pCity, base)
    local d = GameInfo.Districts[base] or {}
    local coast = yes(d.Coast)
    if not freeTile(q, coast) then return false end
    local dist = Map.GetPlotDistance(q:GetX(), q:GetY(), pCity:GetX(), pCity:GetY())
    if dist < 1 or dist > 3 then return false end
    local res = resourceOf(q)
    if res and (res.ResourceClassType == "RESOURCECLASS_LUXURY" or res.ResourceClassType == "RESOURCECLASS_STRATEGIC") then return false end
    local ns = neighbours(q)
    if coast and yes(d.AdjacentToLand) then
        local land = false
        for _, n in ipairs(ns) do if not n:IsWater() then land = true end end
        if not land then return false end
    end
    if yes(d.NoAdjacentCity) then
        for _, n in ipairs(ns) do if isCityCentre(n) then return false end end
    end
    if reqFeatures[base] and not reqFeatures[base][rowName(GameInfo.Features, q:GetFeatureType(), "FeatureType")] then return false end
    if validTerrains[base] and not validTerrains[base][rowName(GameInfo.Terrains, q:GetTerrainType(), "TerrainType")] then return false end
    if yes(d.Aqueduct) then
        if dist ~= 1 then return false end
        if isRiver(q) then return true end
        for _, n in ipairs(ns) do
            local okL, lake = pcall(function() return n:IsLake() end)
            if n:IsMountain() or (okL and lake) or rowName(GameInfo.Features, n:GetFeatureType(), "FeatureType") == "FEATURE_OASIS" then return true end
        end
        return false
    end
    return true
end
-- Legal tiles for a district family in this city: the engine's list for
-- whichever variant this civ builds, else the placement rules when not
-- unlocked yet. Returns tiles, the district type, and "engine" or "estimate".
local UNLOCKED_CACHE = {}
local function candidates(pCity, fam, base)
    for dt in pairs(fam) do
        local list = enginePlots(pCity, dt)
        if list then return list, dt, "engine" end
    end
    if UNLOCKED_CACHE[base] == nil then UNLOCKED_CACHE[base] = unlocked(base) end
    if UNLOCKED_CACHE[base] then return {}, base, "engine" end  -- unlocked, but nothing legal here
    local out = {}
    local ok, owned = pcall(function() return Map.GetCityPlots():GetPurchasedPlots(pCity) end)
    for _, idx in ipairs(ok and owned or {}) do
        local q = Map.GetPlotByIndex(idx)
        if estimateValid(q, pCity, base) then table.insert(out, q) end
    end
    return out, base, "estimate"
end

local function tileValue(q)
    local f, p, g = q:GetYield(0) or 0, q:GetYield(1) or 0, q:GetYield(2) or 0
    local res = resourceOf(q)
    return f + p + g + (res and 2 or 0) + (improvementOf(q) ~= "" and 3 or 0), string.format("%d/%d/%d", f, p, g)
end
local function tileNote(q)
    local parts = {}
    local imp = improvementOf(q)
    if imp ~= "" then table.insert(parts, imp) end
    local res = resourceOf(q)
    if res then table.insert(parts, res.ResourceType) end
    local ft = rowName(GameInfo.Features, q:GetFeatureType(), "FeatureType")
    if ft ~= "" then table.insert(parts, ft) end
    if isRiver(q) then table.insert(parts, "RIVER") end
    return table.concat(parts, ";")
end
local function cityName(c) return clean(Locale.Lookup(c:GetName())) end
local cities = {}
for _, c in pMe:GetCities():Members() do table.insert(cities, c) end
-- The district in family fam a city already has: {t, x, y} or nil
local function cityHas(c, fam)
    for _, d in c:GetDistricts():Members() do
        local row = GameInfo.Districts[d:GetType()]
        if row and fam[row.DistrictType] then
            local ok, x, y = pcall(function() return d:GetX(), d:GetY() end)
            return { t = row.DistrictType, x = ok and x or -1, y = ok and y or -1 }
        end
    end
    return nil
end
"""

def build_district_plan_query(limit: int = 3) -> str:
    """Rank tiles for an Industrial Zone (with its Aqueduct), an Aqueduct, and
    the Government Plaza, in every city.

    Exact where the game allows it, the same calls its placement screen makes
    (AdjacencyBonusSupport.lua): legal tiles from CityManager.GetOperationTargets
    (BUILD, PARAM_DISTRICT_TYPE) and adjacency from plot:GetAdjacencyYield.
    For a district not unlocked yet, the engine lists no tiles, so legality uses
    the placement rules (own land within 3 tiles, no district, wonder, mountain
    or water; an Aqueduct next to the city centre and to a river, lake, oasis or
    mountain) and adjacency is computed from the loaded ruleset's
    District_Adjacencies / Adjacency_YieldChanges; those rows are marked
    "estimate". Bonuses between the planned districts (an Aqueduct's +2 to the
    Industrial Zone, the Plaza's +1 to each neighbour) come from the same tables.
    Civ-unique replacements (DistrictReplaces) are handled. Only our own plots.
    """
    return (
        _LUA_PRELUDE
        + _LUA_DISTRICT_HELPERS
        + """
local LIMIT = __LIMIT__
local FAM = { iz = famOf("DISTRICT_INDUSTRIAL_ZONE"), aq = famOf("DISTRICT_AQUEDUCT"), gov = famOf("DISTRICT_GOVERNMENT") }
local BASE = { iz = "DISTRICT_INDUSTRIAL_ZONE", aq = "DISTRICT_AQUEDUCT", gov = "DISTRICT_GOVERNMENT" }
local UNLOCKED = {}
for fam, base in pairs(BASE) do
    UNLOCKED[fam] = unlocked(base)
    print("DPUNLOCK|" .. fam .. "|" .. (UNLOCKED[fam] and 1 or 0) .. "|" .. prereqOf(base))
end

local REACH = 0
for b in GameInfo.Buildings() do
    if str(b.PrereqDistrict) and FAM.iz[b.PrereqDistrict] and (b.RegionalRange or 0) > REACH and b.RegionalRange < 100 then
        REACH = b.RegionalRange
    end
end
local PROD = GameInfo.Yields["YIELD_PRODUCTION"]

-- What each city already has, and whether the Plaza exists anywhere
local have, govAt = {}, nil
for _, c in ipairs(cities) do
    local h = {}
    for _, d in c:GetDistricts():Members() do
        local row = GameInfo.Districts[d:GetType()]
        if row then
            for fam, set in pairs(FAM) do
                if set[row.DistrictType] then
                    local ok, x, y = pcall(function() return d:GetX(), d:GetY() end)
                    h[fam] = { t = row.DistrictType, x = ok and x or -1, y = ok and y or -1 }
                    if fam == "gov" then govAt = { c = c, x = h.gov.x, y = h.gov.y } end
                end
            end
        end
    end
    have[c:GetID()] = h
    local fresh = false
    pcall(function() fresh = Map.GetPlot(c:GetX(), c:GetY()):IsFreshWater() end)
    local prod = 0
    pcall(function() prod = c:GetYield(PROD.Index) end)
    local function fmt(e) return e and (e.t .. "@" .. e.x .. "," .. e.y) or "" end
    print("DPCITY|" .. c:GetID() .. "|" .. cityName(c) .. "|" .. c:GetX() .. "|" .. c:GetY() .. "|" .. (c:IsCapital() and 1 or 0)
        .. "|" .. (fresh and 1 or 0) .. "|" .. string.format("%.1f", prod) .. "|" .. c:GetPopulation()
        .. "|" .. fmt(h.iz) .. "|" .. fmt(h.aq) .. "|" .. fmt(h.gov))
end

for _, c in ipairs(cities) do
    local h = have[c:GetID()]
    local aqList, aqType, aqSrc = {}, BASE.aq, "engine"
    if not h.aq then aqList, aqType, aqSrc = candidates(c, FAM.aq, BASE.aq) end
    local aqSet = {}
    for _, q in ipairs(aqList) do aqSet[q:GetIndex()] = q end

    -- Industrial Zone, paired with an Aqueduct next to it when the city has none
    local izSpots = {}
    if not h.iz then
        local izList, izType, izSrc = candidates(c, FAM.iz, BASE.iz)
        local bonus = bonusFrom(izType, FAM.aq)
        local rows = {}
        for _, p in ipairs(izList) do
            izSpots[p:GetIndex()] = true
            local adj, asrc = adjacency(p, c, izType, "YIELD_PRODUCTION")
            local pairQ, pairV = nil, 999
            if not h.aq and bonus > 0 then
                for _, q in ipairs(neighbours(p)) do
                    if aqSet[q:GetIndex()] then
                        local v = tileValue(q)
                        if v < pairV then pairQ, pairV = q, v end
                    end
                end
            end
            local reach, names = 0, {}
            for _, oc in ipairs(cities) do
                if Map.GetPlotDistance(p:GetX(), p:GetY(), oc:GetX(), oc:GetY()) <= REACH then
                    reach = reach + 1
                    table.insert(names, cityName(oc))
                end
            end
            local _, yields = tileValue(p)
            table.insert(rows, { p = p, adj = adj, asrc = asrc, pair = pairQ, pb = pairQ and bonus or 0, reach = reach,
                names = table.concat(names, ";"), yields = yields, note = tileNote(p), v = tileValue(p) })
        end
        table.sort(rows, function(a, b)
            if a.adj + a.pb ~= b.adj + b.pb then return a.adj + a.pb > b.adj + b.pb end
            if a.reach ~= b.reach then return a.reach > b.reach end
            return a.v < b.v
        end)
        for i = 1, math.min(LIMIT, #rows) do
            local r = rows[i]
            print("DPIZ|" .. c:GetID() .. "|" .. r.p:GetX() .. "|" .. r.p:GetY() .. "|" .. r.adj .. "|" .. r.asrc .. "|" .. izSrc
                .. "|" .. (r.pair and r.pair:GetX() or -1) .. "|" .. (r.pair and r.pair:GetY() or -1) .. "|" .. r.pb
                .. "|" .. r.reach .. "|" .. r.names .. "|" .. r.yields .. "|" .. r.note .. "|" .. izType
                .. "|" .. (r.pair and tileNote(r.pair) or ""))
        end
        if #rows == 0 then print("DPIZNONE|" .. c:GetID() .. "|" .. izSrc) end
    end

    -- Aqueduct: next to an existing Industrial Zone is worth its bonus; else
    -- prefer tiles that leave a legal Industrial Zone spot beside them
    if not h.aq then
        local izBonus = 0
        if h.iz then izBonus = bonusFrom(h.iz.t, FAM.aq) end
        local rows = {}
        for _, q in ipairs(aqList) do
            local nextToIZ, spots = false, 0
            for _, n in ipairs(neighbours(q)) do
                if h.iz and n:GetX() == h.iz.x and n:GetY() == h.iz.y then nextToIZ = true end
                if izSpots[n:GetIndex()] then spots = spots + 1 end
            end
            local v, yields = tileValue(q)
            table.insert(rows, { q = q, gives = nextToIZ and izBonus or 0, spots = spots, v = v, yields = yields, note = tileNote(q) })
        end
        table.sort(rows, function(a, b)
            if a.gives ~= b.gives then return a.gives > b.gives end
            if a.spots ~= b.spots then return a.spots > b.spots end
            return a.v < b.v
        end)
        for i = 1, math.min(LIMIT, #rows) do
            local r = rows[i]
            print("DPAQ|" .. c:GetID() .. "|" .. r.q:GetX() .. "|" .. r.q:GetY() .. "|" .. r.gives .. "|" .. r.spots .. "|" .. aqSrc
                .. "|" .. r.yields .. "|" .. r.note .. "|" .. aqType)
        end
        if #rows == 0 then print("DPAQNONE|" .. c:GetID() .. "|" .. aqSrc) end
    end
end

-- Government Plaza: one per civilization; +1 to each adjacent district's yield
if govAt then
    print("DPGOVAT|" .. cityName(govAt.c) .. "|" .. govAt.x .. "|" .. govAt.y)
else
    local rows = {}
    for _, c in ipairs(cities) do
        local list, _, src = candidates(c, FAM.gov, BASE.gov)
        for _, p in ipairs(list) do
            local gain, detail, free = 0, {}, 0
            for _, q in ipairs(neighbours(p)) do
                local dt = myDistrict(q)
                if dt then
                    local v, yt = bonusFrom(dt, FAM.gov)
                    if v > 0 then
                        gain = gain + v
                        table.insert(detail, dt .. ":" .. yt .. ":" .. v)
                    end
                elseif freeTile(q, false) and Map.GetPlotDistance(q:GetX(), q:GetY(), c:GetX(), c:GetY()) <= 3 then
                    free = free + 1
                end
            end
            local v, yields = tileValue(p)
            table.insert(rows, { c = c, p = p, gain = gain, detail = table.concat(detail, ";"), free = free, src = src,
                v = v, yields = yields, note = tileNote(p) })
        end
    end
    table.sort(rows, function(a, b)
        if a.gain ~= b.gain then return a.gain > b.gain end
        if a.free ~= b.free then return a.free > b.free end
        if a.c:IsCapital() ~= b.c:IsCapital() then return a.c:IsCapital() end
        return a.v < b.v
    end)
    for i = 1, math.min(LIMIT * 2, #rows) do
        local r = rows[i]
        print("DPGOV|" .. r.c:GetID() .. "|" .. r.p:GetX() .. "|" .. r.p:GetY() .. "|" .. r.gain .. "|" .. r.detail .. "|" .. r.free
            .. "|" .. r.src .. "|" .. r.yields .. "|" .. r.note)
    end
end
print("DPREACH|" .. REACH)
print("{SENTINEL}")
""".replace("__LIMIT__", str(int(limit))).replace("{SENTINEL}", SENTINEL)
    )


def build_district_sites_query(district: str, limit: int = 3) -> str:
    """Rank tiles for one district type in every city that doesn't have it.

    Same sources as build_district_plan_query: the engine's legal tiles and
    adjacency once unlocked, the ruleset's tables before. On top of each tile's
    own adjacency, finds the best partner district for it: any district the
    ruleset says boosts this one (Entertainment Complex or Water Park beside a
    Theater, Harbor beside a Commercial Hub, Aqueduct or Dam beside an
    Industrial Zone, the Government Plaza beside anything), when the city
    lacks it and a legal tile for it sits next to this one.
    """
    base = district.strip().upper()
    return (
        _LUA_PRELUDE
        + _LUA_DISTRICT_HELPERS
        + """
local LIMIT, BASEX = __LIMIT__, "__BASE__"
if GameInfo.Districts[BASEX] == nil then print("ERR:UNKNOWN_DISTRICT|" .. BASEX); print("{SENTINEL}"); return end
local FAMX, MAIN = famOf(BASEX), mainYield(BASEX)
print("DSINFO|" .. BASEX .. "|" .. (MAIN or "") .. "|" .. (unlocked(BASEX) and 1 or 0) .. "|" .. prereqOf(BASEX))

-- Partners: districts whose adjacency bonus feeds this one's main yield
-- (civ-unique variants are left to the base type they replace)
local uniq = {}
pcall(function() for r in GameInfo.DistrictReplaces() do uniq[r.CivUniqueDistrictType] = true end end)
local partners = {}
for _, r in ipairs(rules[BASEX] or {}) do
    local pd = str(r.AdjacentDistrict) and GameInfo.Districts[r.AdjacentDistrict] or nil
    if pd and r.YieldType == MAIN and not yes(pd.CityCenter) and not uniq[pd.DistrictType] then
        partners[pd.DistrictType] = math.max(partners[pd.DistrictType] or 0, r.YieldChange or 0)
    end
end
local GOVF = famOf("DISTRICT_GOVERNMENT")
local govPlaced = false
for _, c in ipairs(cities) do if cityHas(c, GOVF) then govPlaced = true end end

for _, c in ipairs(cities) do
    print("DSCITY|" .. c:GetID() .. "|" .. cityName(c))
    local has = cityHas(c, FAMX)
    if has then
        print("DSHAS|" .. c:GetID() .. "|" .. has.t .. "|" .. has.x .. "|" .. has.y)
    else
        local list, dtype, src = candidates(c, FAMX, BASEX)
        local pTiles = {}
        for pd, v in pairs(partners) do
            local pf = famOf(pd)
            if not cityHas(c, pf) and not (GOVF[pd] and govPlaced) then
                local pl = candidates(c, pf, pd)
                local set = {}
                for _, q in ipairs(pl) do set[q:GetIndex()] = true end
                pTiles[pd] = { set = set, v = v }
            end
        end
        local rows = {}
        for _, p in ipairs(list) do
            local adj, asrc = adjacency(p, c, dtype, MAIN)
            local bestPd, bestQ, bestV = nil, nil, 0
            for pd, info in pairs(pTiles) do
                if info.v > bestV then
                    for _, q in ipairs(neighbours(p)) do
                        if info.set[q:GetIndex()] and q:GetIndex() ~= p:GetIndex() then bestPd, bestQ, bestV = pd, q, info.v; break end
                    end
                end
            end
            local v, yields = tileValue(p)
            table.insert(rows, { p = p, adj = adj, asrc = asrc, pd = bestPd, q = bestQ, pv = bestV, v = v, yields = yields, note = tileNote(p) })
        end
        table.sort(rows, function(a, b)
            if a.adj + a.pv ~= b.adj + b.pv then return a.adj + a.pv > b.adj + b.pv end
            if a.adj ~= b.adj then return a.adj > b.adj end
            return a.v < b.v
        end)
        for i = 1, math.min(LIMIT, #rows) do
            local r = rows[i]
            print("DSITE|" .. c:GetID() .. "|" .. r.p:GetX() .. "|" .. r.p:GetY() .. "|" .. r.adj .. "|" .. r.asrc .. "|" .. src
                .. "|" .. (r.pd or "") .. "|" .. (r.q and r.q:GetX() or -1) .. "|" .. (r.q and r.q:GetY() or -1) .. "|" .. r.pv
                .. "|" .. r.yields .. "|" .. r.note .. "|" .. dtype)
        end
        if #rows == 0 then print("DSNONE|" .. c:GetID() .. "|" .. src) end
    end
end
print("{SENTINEL}")
""".replace("__LIMIT__", str(int(limit))).replace("__BASE__", base.replace('"', "")).replace("{SENTINEL}", SENTINEL)
    )


def parse_district_sites(lines: list[str]) -> dict:
    out: dict = {"district": "", "yield": "", "unlocked": True, "prereq": "", "cities": {}, "has": [], "sites": [], "none": []}
    for line in lines:
        if line.startswith("ERR:UNKNOWN_DISTRICT"):
            raise ValueError(f"Unknown district '{line.split('|', 1)[-1]}'.")
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            if p[0] == "DSINFO":
                out.update(district=p[1], yield_=p[2], unlocked=p[3] == "1", prereq=p[4])
                out["yield"] = out.pop("yield_")
            elif p[0] == "DSCITY":
                out["cities"][int(p[1])] = p[2]
            elif p[0] == "DSHAS":
                out["has"].append({"city_id": int(p[1]), "type": p[2], "x": int(p[3]), "y": int(p[4])})
            elif p[0] == "DSITE":
                out["sites"].append({
                    "city_id": int(p[1]), "x": int(p[2]), "y": int(p[3]), "adjacency": int(float(p[4])),
                    "adjacency_source": p[5], "tiles_source": p[6],
                    "partner": p[7] or None, "partner_at": (int(p[8]), int(p[9])) if int(p[8]) >= 0 else None,
                    "partner_bonus": int(float(p[10])), "tile_yields": p[11], "tile": _split(p[12]), "district_type": p[13],
                })
            elif p[0] == "DSNONE":
                out["none"].append(int(p[1]))
        except (ValueError, IndexError):
            continue
    return out


# ---------------------------------------------------------------------------
# Wiki: a leader's and civ's uniques, straight from the loaded ruleset
# ---------------------------------------------------------------------------


def build_civ_wiki_query(query: str = "") -> str:
    """Abilities, unique units / buildings / districts / improvements, start
    bias and AI agenda for one leader, read from GameInfo with the game's own
    text (Locale.Lookup), so mods and patches are reflected. `query` is a
    leader type, or text matched against leader and civ names; empty = you.
    Like the Civilopedia, it describes rules, not anyone's game state.
    """
    q = query.strip().replace('"', "").replace("\\", "")
    return (
        _LUA_PRELUDE
        + """
local Q = "__Q__"
local function L(key)
    if key == nil or key == "" then return "" end
    local ok, v = pcall(function() return Locale.Lookup(key) end)
    local text = clean(ok and v or key)
    -- No text in the game for this key (Lookup hands the key back): show nothing
    if text == key and text:find("^LOC_") then return "" end
    text = text:gsub("[\\r\\n]+", " ")
    return text
end
local function skip(lt)
    return lt == "LEADER_DEFAULT" or lt:find("MINOR") or lt:find("BARBARIAN") or lt:find("FREE_CITIES")
end
local civOf = {}
pcall(function() for r in GameInfo.CivilizationLeaders() do civOf[r.LeaderType] = r.CivilizationType end end)

local leaderType = nil
if Q == "" then
    pcall(function() leaderType = PlayerConfigurations[me]:GetLeaderTypeName() end)
elseif GameInfo.Leaders[Q] then
    leaderType = Q
else
    local q, n = string.lower(Q), 0
    for row in GameInfo.Leaders() do
        local lt = row.LeaderType
        if not skip(lt) then
            local civ = civOf[lt] and GameInfo.Civilizations[civOf[lt]]
            local hay = string.lower(lt .. " " .. L(row.Name) .. " " .. (civ and (civ.CivilizationType .. " " .. L(civ.Name)) or ""))
            if hay:find(q, 1, true) then
                n = n + 1
                if n <= 12 then print("WIKIMATCH|" .. lt .. "|" .. L(row.Name) .. "|" .. (civ and L(civ.Name) or "")) end
                leaderType = leaderType or lt
            end
        end
    end
end
if leaderType == nil or GameInfo.Leaders[leaderType] == nil then print("ERR:NO_LEADER|" .. Q); print("{SENTINEL}"); return end
local civType = civOf[leaderType] or ""
local civRow = GameInfo.Civilizations[civType]
print("WIKILEADER|" .. leaderType .. "|" .. L(GameInfo.Leaders[leaderType].Name) .. "|" .. civType .. "|" .. (civRow and L(civRow.Name) or ""))

local traits = {}
local function addTraits(tbl, key, owner, scope)
    pcall(function()
        for r in tbl() do
            if r[key] == owner then
                traits[r.TraitType] = true
                local t = GameInfo.Traits[r.TraitType]
                local name, desc = t and L(t.Name) or "", t and L(t.Description) or ""
                if name ~= "" and desc ~= "" and not name:find("NONE") then
                    print("WIKITRAIT|" .. scope .. "|" .. r.TraitType .. "|" .. name .. "|" .. desc)
                end
            end
        end
    end)
end
addTraits(GameInfo.LeaderTraits, "LeaderType", leaderType, "leader")
addTraits(GameInfo.CivilizationTraits, "CivilizationType", civType, "civ")

local function replaces(tbl, uniqueKey, replacesKey, t)
    local out = ""
    pcall(function() for r in tbl() do if r[uniqueKey] == t then out = r[replacesKey] end end end)
    return out
end
for row in GameInfo.Units() do
    if row.TraitType and traits[row.TraitType] then
        print("WIKIUNIT|" .. row.UnitType .. "|" .. L(row.Name) .. "|" .. (row.Cost or 0) .. "|" .. (row.Combat or 0) .. "|" .. (row.RangedCombat or 0)
            .. "|" .. (row.BaseMoves or 0) .. "|" .. (row.PrereqTech or row.PrereqCivic or "") .. "|" .. replaces(GameInfo.UnitReplaces, "CivUniqueUnitType", "ReplacesUnitType", row.UnitType)
            .. "|" .. L(row.Description))
    end
end
for row in GameInfo.Buildings() do
    if row.TraitType and traits[row.TraitType] then
        print("WIKIBUILDING|" .. row.BuildingType .. "|" .. L(row.Name) .. "|" .. (row.Cost or 0) .. "|" .. (row.PrereqTech or row.PrereqCivic or "")
            .. "|" .. replaces(GameInfo.BuildingReplaces, "CivUniqueBuildingType", "ReplacesBuildingType", row.BuildingType) .. "|" .. L(row.Description))
    end
end
for row in GameInfo.Districts() do
    if row.TraitType and traits[row.TraitType] then
        print("WIKIDISTRICT|" .. row.DistrictType .. "|" .. L(row.Name) .. "|" .. (row.Cost or 0) .. "|" .. (row.PrereqTech or row.PrereqCivic or "")
            .. "|" .. replaces(GameInfo.DistrictReplaces, "CivUniqueDistrictType", "ReplacesDistrictType", row.DistrictType) .. "|" .. L(row.Description))
    end
end
for row in GameInfo.Improvements() do
    if row.TraitType and traits[row.TraitType] then
        print("WIKIIMPROVEMENT|" .. row.ImprovementType .. "|" .. L(row.Name) .. "|" .. (row.PrereqTech or row.PrereqCivic or "") .. "|" .. L(row.Description))
    end
end
for _, spec in ipairs({{"StartBiasTerrains", "TerrainType"}, {"StartBiasFeatures", "FeatureType"}, {"StartBiasResources", "ResourceType"}}) do
    pcall(function()
        for r in GameInfo[spec[1]]() do
            if r.CivilizationType == civType then print("WIKIBIAS|" .. r[spec[2]] .. "|" .. (r.Tier or 0)) end
        end
    end)
end
pcall(function()
    for r in GameInfo.HistoricalAgendas() do
        if r.LeaderType == leaderType then
            local a = GameInfo.Agendas[r.AgendaType]
            if a then print("WIKIAGENDA|" .. L(a.Name) .. "|" .. L(a.Description)) end
        end
    end
end)
print("{SENTINEL}")
""".replace("__Q__", q).replace("{SENTINEL}", SENTINEL)
    )


def parse_civ_wiki(lines: list[str]) -> dict:
    out: dict = {"leader_type": "", "leader": "", "civ_type": "", "civ": "", "matches": [], "traits": [], "units": [],
                 "buildings": [], "districts": [], "improvements": [], "start_bias": [], "agendas": []}
    for line in lines:
        if line.startswith("ERR:NO_LEADER"):
            raise ValueError(f"No leader or civilization matches '{line.split('|', 1)[-1]}'.")
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            tag = p[0]
            if tag == "WIKILEADER":
                out.update(leader_type=p[1], leader=p[2], civ_type=p[3], civ=p[4])
            elif tag == "WIKIMATCH":
                out["matches"].append({"leader_type": p[1], "leader": p[2], "civ": p[3]})
            elif tag == "WIKITRAIT":
                out["traits"].append({"scope": p[1], "type": p[2], "name": p[3], "description": p[4]})
            elif tag == "WIKIUNIT":
                out["units"].append({"type": p[1], "name": p[2], "cost": int(float(p[3])), "combat": int(float(p[4])),
                                     "ranged": int(float(p[5])), "moves": int(float(p[6])), "unlock": p[7], "replaces": p[8],
                                     "description": p[9]})
            elif tag in ("WIKIBUILDING", "WIKIDISTRICT"):
                out["buildings" if tag == "WIKIBUILDING" else "districts"].append(
                    {"type": p[1], "name": p[2], "cost": int(float(p[3])), "unlock": p[4], "replaces": p[5], "description": p[6]})
            elif tag == "WIKIIMPROVEMENT":
                out["improvements"].append({"type": p[1], "name": p[2], "unlock": p[3], "description": p[4]})
            elif tag == "WIKIBIAS":
                out["start_bias"].append({"type": p[1], "tier": int(float(p[2]))})
            elif tag == "WIKIAGENDA":
                out["agendas"].append({"name": p[1], "description": p[2]})
        except (ValueError, IndexError):
            continue
    return out


# ---------------------------------------------------------------------------
# Appeal map (Bull Moose Teddy and National Parks)
# ---------------------------------------------------------------------------


def build_appeal_query(city_id: int | None = None) -> str:
    """Every tile in your cities' borders with its appeal and what drives it:
    next to a mountain or natural wonder (Bull Moose science), next to woods
    or a world wonder (Bull Moose culture), the neighbours that cost appeal
    (Improvements / Districts / Features with negative Appeal in the ruleset),
    and free neighbouring land where a +appeal district or woods could go.
    Only your own plots, so nothing hidden is read.
    """
    city = -1 if city_id is None else int(city_id)
    return (
        _LUA_PRELUDE
        + _LUA_DISTRICT_HELPERS
        + """
local CITY = __CITY__
local SCI = GameInfo.Yields["YIELD_SCIENCE"]
local CUL = GameInfo.Yields["YIELD_CULTURE"]
local function appealOf(tbl, i, key)
    if i == nil or i < 0 then return 0 end
    local r = tbl[i]
    return r and (r.Appeal or 0) or 0
end
for _, c in ipairs(cities) do
    if CITY < 0 or c:GetID() == CITY then
        print("APPEALCITY|" .. c:GetID() .. "|" .. cityName(c))
        local ok, owned = pcall(function() return Map.GetCityPlots():GetPurchasedPlots(c) end)
        for _, idx in ipairs(ok and owned or {}) do
            local plot = Map.GetPlotByIndex(idx)
            if plot and plot:GetOwner() == me and not isCityCentre(plot) then
                local adjM, adjNW, adjW, adjWonder, free = 0, 0, 0, 0, 0
                local negs = {}
                for _, n in ipairs(neighbours(plot)) do
                    if vis:IsRevealed(n:GetIndex()) then
                        if n:IsMountain() then adjM = adjM + 1 end
                        if naturalWonder(n) then adjNW = adjNW + 1 end
                        if rowName(GameInfo.Features, n:GetFeatureType(), "FeatureType") == "FEATURE_FOREST" then adjW = adjW + 1 end
                        if builtWonder(n) then adjWonder = adjWonder + 1 end
                        local imp = improvementOf(n)
                        if imp ~= "" and appealOf(GameInfo.Improvements, n:GetImprovementType(), "") < 0 then
                            table.insert(negs, imp .. "@" .. n:GetX() .. "," .. n:GetY())
                        end
                        local dt = myDistrict(n)
                        if dt and appealOf(GameInfo.Districts, n:GetDistrictType(), "") < 0 then
                            table.insert(negs, dt .. "@" .. n:GetX() .. "," .. n:GetY())
                        end
                        if freeTile(n, false) and improvementOf(n) == "" then free = free + 1 end
                    end
                end
                local appeal = 0
                pcall(function() appeal = plot:GetAppeal() end)
                local sci, cul = 0, 0
                pcall(function() sci = plot:GetYield(SCI.Index) end)
                pcall(function() cul = plot:GetYield(CUL.Index) end)
                local dt = myDistrict(plot) or ""
                print("APPEAL|" .. c:GetID() .. "|" .. plot:GetX() .. "|" .. plot:GetY() .. "|" .. appeal .. "|" .. adjM .. "|" .. adjNW
                    .. "|" .. adjW .. "|" .. adjWonder .. "|" .. ((plot:IsMountain() or naturalWonder(plot)) and 1 or 0) .. "|" .. (plot:IsWater() and 1 or 0)
                    .. "|" .. improvementOf(plot) .. "|" .. dt .. "|" .. rowName(GameInfo.Features, plot:GetFeatureType(), "FeatureType")
                    .. "|" .. ((plot:GetWorkerCount() or 0) > 0 and 1 or 0) .. "|" .. sci .. "|" .. cul .. "|" .. table.concat(negs, ";") .. "|" .. free)
            end
        end
    end
end
print("{SENTINEL}")
""".replace("__CITY__", str(city)).replace("{SENTINEL}", SENTINEL)
    )


def parse_appeal(lines: list[str]) -> dict:
    out: dict = {"cities": {}, "tiles": []}
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            if p[0] == "APPEALCITY":
                out["cities"][int(p[1])] = p[2]
            elif p[0] == "APPEAL":
                negs = []
                for item in _split(p[17]):
                    t, _, xy = item.partition("@")
                    x, _, y = xy.partition(",")
                    negs.append({"type": t, "x": int(x), "y": int(y)})
                out["tiles"].append({
                    "city_id": int(p[1]), "x": int(p[2]), "y": int(p[3]), "appeal": int(float(p[4])),
                    "adj_mountains": int(p[5]), "adj_natural_wonders": int(p[6]), "adj_woods": int(p[7]),
                    "adj_wonders": int(p[8]), "is_mountain_or_wonder": p[9] == "1", "water": p[10] == "1",
                    "improvement": p[11], "district": p[12], "feature": p[13], "worked": p[14] == "1",
                    "science": float(p[15]), "culture": float(p[16]), "negatives": negs, "free_neighbours": int(p[18]),
                })
        except (ValueError, IndexError):
            continue
    return out


# ---------------------------------------------------------------------------
# City-states: envoys and trade routes (Rough Rider Teddy's double envoys)
# ---------------------------------------------------------------------------


def build_city_states_query() -> str:
    """Met city-states: type, your envoys, the suzerain (named only if you've
    met them), whether you trade with them, war, and distance from your
    nearest city to their capital (only if you've revealed it). Also how many
    envoys you have to give. All of it is on the game's city-state screen.
    """
    return (
        _LUA_PRELUDE
        + """
local routesTo = {}
for _, c in pMe:GetCities():Members() do
    pcall(function()
        for _, r in ipairs(c:GetTrade():GetOutgoingRoutes()) do
            routesTo[r.DestinationCityPlayer] = (routesTo[r.DestinationCityPlayer] or 0) + 1
        end
    end)
end
local toGive = 0
pcall(function() toGive = pMe:GetInfluence():GetTokensToGive() end)
print("CSME|" .. toGive)
for i = 0, 63 do
    local p = Players[i]
    if p and i ~= me and p:IsAlive() and not p:IsMajor() and not p:IsBarbarian() and pDiplo:HasMet(i) then
        local inf = p:GetInfluence()
        local okR, can = pcall(function() return inf:CanReceiveInfluence() end)
        if okR and can then
            local envoys, suz = 0, -1
            pcall(function() envoys = inf:GetTokensReceived(me) end)
            pcall(function() suz = inf:GetSuzerain() end)
            local suzName = ""
            if suz == me then suzName = "you"
            elseif suz ~= nil and suz >= 0 then
                if pDiplo:HasMet(suz) then suzName = clean(Locale.Lookup(PlayerConfigurations[suz]:GetCivilizationShortDescription()))
                else suzName = "a civilization you haven't met" end
            end
            local kind = ""
            pcall(function()
                local lt = PlayerConfigurations[i]:GetLeaderTypeName()
                local row = GameInfo.Leaders[lt]
                kind = (row and row.InheritFrom or ""):gsub("LEADER_MINOR_CIV_", "")
            end)
            local dist = -1
            pcall(function()
                local cap = p:GetCities():GetCapitalCity()
                if cap and vis:IsRevealed(cap:GetX(), cap:GetY()) then
                    for _, c in pMe:GetCities():Members() do
                        local d = Map.GetPlotDistance(c:GetX(), c:GetY(), cap:GetX(), cap:GetY())
                        if dist < 0 or d < dist then dist = d end
                    end
                end
            end)
            local war = false
            pcall(function() war = pDiplo:IsAtWarWith(i) end)
            print("CS|" .. i .. "|" .. clean(Locale.Lookup(PlayerConfigurations[i]:GetCivilizationShortDescription())) .. "|" .. kind
                .. "|" .. envoys .. "|" .. suzName .. "|" .. (routesTo[i] or 0) .. "|" .. dist .. "|" .. (war and 1 or 0))
        end
    end
end
print("{SENTINEL}")
""".replace("{SENTINEL}", SENTINEL)
    )


def parse_city_states(lines: list[str]) -> dict:
    out: dict = {"envoys_to_give": 0, "city_states": []}
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            if p[0] == "CSME":
                out["envoys_to_give"] = int(float(p[1]))
            elif p[0] == "CS":
                out["city_states"].append({
                    "player_id": int(p[1]), "name": p[2], "type": p[3].title(), "envoys": int(float(p[4])),
                    "suzerain": p[5], "routes": int(p[6]), "distance": int(p[7]), "at_war": p[8] == "1",
                })
        except (ValueError, IndexError):
            continue
    return out


def _split(s: str) -> list[str]:
    return [x for x in s.split(";") if x]


def _have(s: str) -> dict | None:
    if not s:
        return None
    t, _, xy = s.partition("@")
    x, _, y = xy.partition(",")
    return {"type": t, "x": int(x), "y": int(y)}


def parse_district_plan(lines: list[str]) -> dict:
    plan: dict = {"cities": {}, "unlocked": {}, "prereq": {}, "industrial": [], "aqueduct": [], "government": [],
                  "government_at": None, "none": [], "reach": 0}
    for line in lines:
        if line.startswith("ERR:"):
            raise ValueError(line)
        p = line.split("|")
        try:
            if p[0] == "DPUNLOCK":
                plan["unlocked"][p[1]] = p[2] == "1"
                plan["prereq"][p[1]] = p[3]
            elif p[0] == "DPCITY":
                plan["cities"][int(p[1])] = {
                    "id": int(p[1]), "name": p[2], "x": int(p[3]), "y": int(p[4]), "capital": p[5] == "1",
                    "fresh_water": p[6] == "1", "production": float(p[7]), "population": int(p[8]),
                    "industrial": _have(p[9]), "aqueduct": _have(p[10]), "government": _have(p[11]),
                }
            elif p[0] == "DPIZ":
                plan["industrial"].append({
                    "city_id": int(p[1]), "x": int(p[2]), "y": int(p[3]), "adjacency": int(float(p[4])),
                    "adjacency_source": p[5], "tiles_source": p[6],
                    "aqueduct": (int(p[7]), int(p[8])) if int(p[7]) >= 0 else None, "aqueduct_bonus": int(float(p[9])),
                    "reach": int(p[10]), "reach_cities": _split(p[11]), "tile_yields": p[12], "tile": _split(p[13]),
                    "district": p[14], "aqueduct_tile": _split(p[15]) if len(p) > 15 else [],
                })
            elif p[0] == "DPAQ":
                plan["aqueduct"].append({
                    "city_id": int(p[1]), "x": int(p[2]), "y": int(p[3]), "gives_industrial": int(float(p[4])),
                    "industrial_spots": int(p[5]), "tiles_source": p[6], "tile_yields": p[7], "tile": _split(p[8]),
                    "district": p[9],
                })
            elif p[0] == "DPGOV":
                plan["government"].append({
                    "city_id": int(p[1]), "x": int(p[2]), "y": int(p[3]), "gain": int(float(p[4])),
                    "boosts": [tuple(d.split(":")) for d in _split(p[5])], "free_neighbours": int(p[6]),
                    "tiles_source": p[7], "tile_yields": p[8], "tile": _split(p[9]),
                })
            elif p[0] == "DPGOVAT":
                plan["government_at"] = {"city": p[1], "x": int(p[2]), "y": int(p[3])}
            elif p[0] in ("DPIZNONE", "DPAQNONE"):
                plan["none"].append(("industrial" if p[0] == "DPIZNONE" else "aqueduct", int(p[1])))
            elif p[0] == "DPREACH":
                plan["reach"] = int(p[1])
        except (ValueError, IndexError):
            continue
    return plan



# ---------------------------------------------------------------------------
# Rule tables from the running game (replaces hard-coded gamedata when live)
# ---------------------------------------------------------------------------


def build_rules_query() -> str:
    """Entertainment/housing per building and district, and how many cities each
    luxury feeds (Resources.Happiness), straight from GameInfo — so the numbers
    match the ruleset this game loaded. REA showed rulesets differ (e.g. Palace
    amenities 1 vs 2 between two cached databases)."""
    return f"""
for row in GameInfo.Buildings() do
    local e, h, r = row.Entertainment or 0, row.Housing or 0, row.RegionalRange or 0
    if e ~= 0 or h ~= 0 then print("RB|" .. row.BuildingType .. "|" .. e .. "|" .. h .. "|" .. r) end
end
for row in GameInfo.Districts() do
    local e, h = row.Entertainment or 0, row.Housing or 0
    if e ~= 0 or h ~= 0 then print("RD|" .. row.DistrictType .. "|" .. e .. "|" .. h) end
end
for row in GameInfo.Resources() do
    if row.ResourceClassType == "RESOURCECLASS_LUXURY" then print("RL|" .. row.ResourceType .. "|" .. (row.Happiness or 0)) end
end
print("{SENTINEL}")
"""


def parse_rules(lines: list[str]) -> dict:
    out: dict = {
        "entertainment_buildings": {},
        "regional_entertainment": set(),
        "housing_buildings": {},
        "entertainment_districts": {},
        "housing_districts": {},
        "luxury_cities": {},
    }
    for line in lines:
        p = line.split("|")
        try:
            if p[0] == "RB" and len(p) >= 5:
                e, h, r = int(float(p[2])), int(float(p[3])), int(float(p[4]))
                if e:
                    out["entertainment_buildings"][p[1]] = e
                    if r:
                        out["regional_entertainment"].add(p[1])
                if h:
                    out["housing_buildings"][p[1]] = h
            elif p[0] == "RD" and len(p) >= 4:
                e, h = int(float(p[2])), int(float(p[3]))
                if e:
                    out["entertainment_districts"][p[1]] = e
                if h:
                    out["housing_districts"][p[1]] = h
            elif p[0] == "RL" and len(p) >= 3:
                out["luxury_cities"][p[1]] = int(float(p[2]))
        except ValueError:
            continue
    return out
