-- Headless host for the user's installed Path of Building 2.
-- Stubs the SimpleGraphic API so PoB2's own calc modules run without a window,
-- never runs the updater, and never writes settings back into the install.

local callbackTable = { }
local mainObject
function runCallback(name, ...)
	if callbackTable[name] then return callbackTable[name](...)
	elseif mainObject and mainObject[name] then return mainObject[name](mainObject, ...) end
end
function SetCallback(name, func) callbackTable[name] = func end
function GetCallback(name) return callbackTable[name] end
function SetMainObject(obj) mainObject = obj end

local imageHandleClass = { }
imageHandleClass.__index = imageHandleClass
function NewImageHandle() return setmetatable({ }, imageHandleClass) end
function imageHandleClass:Load() self.valid = true end
function imageHandleClass:Unload() self.valid = false end
function imageHandleClass:IsValid() return self.valid end
function imageHandleClass:SetLoadingPriority() end
function imageHandleClass:ImageSize() return 1, 1 end

function RenderInit() end
function GetScreenSize() return 1920, 1080 end
function GetScreenScale() return 1 end
function GetDPIScaleOverridePercent() return 0 end
function SetDPIScaleOverridePercent() end
function SetClearColor() end
function SetDrawLayer() end
function SetViewport() end
function SetDrawColor() end
function DrawImage() end
function DrawImageQuad() end
function DrawString() end
function DrawStringWidth() return 1 end
function DrawStringCursorIndex() return 0 end
function StripEscapes(text) return text:gsub("%^%d", ""):gsub("%^x%x%x%x%x%x%x", "") end
function GetAsyncCount() return 0 end
function NewFileSearch() end
function SetWindowTitle() end
function GetCursorPos() return 0, 0 end
function SetCursorPos() end
function ShowCursor() end
function IsKeyDown() return false end
function Copy() end
function Paste() return "" end
function Deflate() return "" end
function Inflate() return "" end
function GetTime() return math.floor(os.clock() * 1000) end
function GetScriptPath() return "" end
function GetRuntimePath() return "" end
-- A throwaway user path so PoB2 never reads or writes the real Settings.xml
function GetUserPath() return POA_USER_PATH or "" end
function MakeDir() end
function RemoveDir() end
function SetWorkDir() end
function GetWorkDir() return "" end
function LaunchSubScript() end
function AbortSubScript() end
function IsSubScriptRunning() return false end
function GetSubScript() end
function LoadModule(fileName, ...)
	fileName = fileName:gsub("\\", "/")
	if not fileName:match("%.lua") then fileName = fileName .. ".lua" end
	local func, err = loadfile(fileName)
	if func then return func(...) end
	error("LoadModule() error loading '" .. fileName .. "': " .. err)
end
function PCall(func, ...)
	local ret = { pcall(func, ...) }
	if ret[1] then table.remove(ret, 1) return nil, unpack(ret) end
	return ret[2]
end
function PLoadModule(fileName, ...)
	fileName = fileName:gsub("\\", "/")
	if not fileName:match("%.lua") then fileName = fileName .. ".lua" end
	local func, err = loadfile(fileName)
	if func then return PCall(func, ...) end
	error("PLoadModule() error loading '" .. fileName .. "': " .. err)
end
function ConPrintf() end
-- stdout is the JSON channel to the Python worker; keep it clean
print = function() end
function ConPrintTable() end
function ConExecute() end
function ConClear() end
function SpawnProcess() end
function OpenURL() end
function SetProfiling() end
function Restart() end
function Exit() end
function TakeScreenshot() end
function GetCloudProvider() return nil end

arg = arg or { }

-- Pure-Lua fallback for lua-utf8 when running headless on Linux/macOS without the C module.
-- PoB2 only calls lua-utf8 for number formatting (Common.lua) and edit-box cursor movement.
local _utf8_fallback = {
	reverse = string.reverse,
	gsub = string.gsub,
	find = string.find,
	sub = string.sub,
	match = string.match,
	len = function(s) return #s end,
	lower = string.lower,
	upper = string.upper,
	byte = string.byte,
	char = string.char,
	next = function(s, i, step)
		step = step or 1
		local pos = (i or 1) + step
		if pos < 1 or pos > #s + 1 then return nil end
		return pos
	end,
}

local l_require = require
function require(name)
	if name == "lcurl.safe" or name == "lcurl" then return nil end
	if name == "lua-utf8" then
		local ok, mod = pcall(l_require, name)
		if ok and mod then return mod end
		return _utf8_fallback
	end
	return l_require(name)
end

-- PoB2's Launch.lua starts with a SimpleGraphic directive (`#@ SimpleGraphic`) on line 1.
-- LuaJIT only skips `#!` shebangs natively, so strip a leading `#@` line while keeping the newline
-- so Lua error line numbers stay unchanged.
local function _dofile_strip_directive(path)
	local f, openErr = io.open(path, "rb")
	if not f then error("cannot open " .. tostring(path) .. ": " .. tostring(openErr)) end
	local src = f:read("*a")
	f:close()
	-- A UTF-8 BOM (Windows editors / some Rusty PoB2 builds) would hide the directive from the pattern.
	src = src:gsub("^\239\187\191", "")
	src = src:gsub("^#@[^\r\n]*", "")
	local chunk, loadErr = loadstring(src, "@" .. path)
	-- Level 0: report the Launch.lua syntax error as-is, not prefixed with a headless.lua location.
	if not chunk then error(loadErr, 0) end
	return chunk()
end

_dofile_strip_directive("Launch.lua")
-- Skip the update check: never touch the install
launch.CheckForUpdate = function() end
mainObject.continuousIntegrationMode = false
runCallback("OnInit")
runCallback("OnFrame")
if mainObject.promptMsg then error("PoB2 failed to start: " .. tostring(mainObject.promptMsg)) end
POA_BOOTED = true

-- ---------------------------------------------------------------------------
-- Path of Assistant API (called from pob_engine/worker.py)
-- ---------------------------------------------------------------------------
local json = l_require("dkjson")

local STAT_KEYS = {
	"FullDPS", "CombinedDPS", "TotalDPS", "AverageDamage",
	"Life", "EnergyShield", "Mana", "Spirit", "SpiritUnreserved", "Armour", "Evasion",
	"Str", "Dex", "Int", "ReqStr", "ReqDex", "ReqInt",
	"FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"FireResistTotal", "ColdResistTotal", "LightningResistTotal", "ChaosResistTotal",
	"TotalEHP", "MovementSpeedMod",
}

local function pickStats(output)
	local stats = { }
	if not output then return stats end
	for _, key in ipairs(STAT_KEYS) do
		local v = output[key]
		if type(v) == "number" and v == v and v ~= math.huge and v ~= -math.huge then
			stats[key] = v
		end
	end
	-- A minion skill's damage is a separate output: the player's own DPS stays 0
	for _, key in ipairs({ "CombinedDPS", "TotalDPS" }) do
		local v = output.Minion and output.Minion[key]
		if type(v) == "number" and v == v and v > 0 and v ~= math.huge then
			stats["Minion" .. key] = v
		end
	end
	return stats
end

-- The stat that says how much damage the build does: the Full DPS roll-up when the build uses it,
-- the minions' DPS when the main skill only deals damage through them, else the main skill's DPS
local function dpsStat(output, useFullDPS)
	if useFullDPS then return "FullDPS" end
	local minion = output and output.Minion and output.Minion.CombinedDPS
	if type(minion) == "number" and minion > 0 and (output.CombinedDPS or 0) <= 0 then
		return "MinionCombinedDPS"
	end
	return "CombinedDPS"
end

local function currentBuild()
	return mainObject.main.modes["BUILD"]
end

function poa_load_build(xmlText)
	-- PoB2 keeps the previous build's tabs when it cannot read the new XML: drop them first, so a
	-- failed load is an error and never the last character's items and stats
	local previous = currentBuild()
	if previous then
		previous.itemsTab, previous.calcsTab = nil, nil
	end
	mainObject.main:SetMode("BUILD", false, "Path of Assistant", xmlText)
	runCallback("OnFrame")
	local build = currentBuild()
	if not build or not build.calcsTab or not build.calcsTab.mainOutput then
		return json.encode({ ok = false, error = "PoB2 could not calculate this build." })
	end
	return json.encode({ ok = true, stats = pickStats(build.calcsTab.mainOutput) })
end

-- True when the item may go in this slot of the active item set / weapon set (shared by compare and equip)
local function slotAccepts(build, item, slotName, slot)
	local itemsTab = build.itemsTab
	local weaponSet = build.calcsTab.mainEnv and build.calcsTab.mainEnv.weaponSet or itemsTab.activeItemSet.weaponSet
	return itemsTab:IsItemValidForSlot(item, slotName) and not slot.inactive
		and (not slot.weaponSet or slot.weaponSet == weaponSet)
		and (slot.weaponSet or slot.shown()) and true or false
end

-- Resistances that change nothing about the damage this character takes: chaos under Chaos Inoculation,
-- lightning with "Lightning Resistance does not affect Lightning damage taken" (Doryani's Prototype).
-- `override` is the item swap behind `output`, so replacing the item that gives the effect ends it.
local function ignoredResists(build, output, override)
	local ignored = { }
	local ok, env = pcall(build.calcsTab.calcs.initEnv, build, "CALCULATOR", override)
	for _, element in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
		if (ok and env and env.modDB:Flag(nil, "SelfIgnore" .. element .. "Resistance"))
			or (element == "Chaos" and output and output.ChaosInoculation) then
			ignored[#ignored + 1] = element .. "Resist"
		end
	end
	return ignored
end

-- Stats the way poa_compare reports them (FullDPS when the build uses it)
local function buildStats(build)
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local useFullDPS = (calcBase and (calcBase.FullDPS or 0) > 0) or false
	local stats = useFullDPS and calcFunc({ }, true) or calcBase
	local picked = pickStats(stats)
	picked.IgnoredResists = ignoredResists(build, stats)
	return picked, dpsStat(stats, useFullDPS)
end

-- Equip an item in one slot of the loaded build and return the new build XML.
-- argText is JSON: { item = "<item text>", slot = "<PoB2 slot name>" }.
-- Nothing is written to disk: SaveDB only composes the XML text. The build is then loaded again
-- from that XML, so the stats returned (and every later compare) come from exactly what was saved.
function poa_equip(argText)
	local args = json.decode(argText)
	if type(args) ~= "table" or type(args.item) ~= "string" or type(args.slot) ~= "string" then
		return json.encode({ ok = false, error = "Bad equip request." })
	end
	local build = currentBuild()
	if not build or not build.itemsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local itemsTab = build.itemsTab
	local slotName = args.slot
	local slot = itemsTab.slots[slotName]
	if not slot or slot.nodeId then
		return json.encode({ ok = false, error = "PoB2 has no equipment slot named '" .. slotName .. "' in this build." })
	end
	local item = new("Item"):Item((args.item:gsub("\r\n", "\n")))
	if not item.base then
		return json.encode({ ok = false, error = "PoB2 could not read this item." })
	end
	if not slotAccepts(build, item, slotName, slot) then
		return json.encode({ ok = false, error = "PoB2 says this item cannot go in " .. slotName .. " in this build." })
	end

	local replaced = itemsTab.items[slot.selItemId]
	local replacedName = replaced and replaced.name or nil
	-- From here on the loaded build is changed: any failure must make the caller reload it
	itemsTab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	itemsTab:PopulateSlots()
	build.buildFlag = true
	runCallback("OnFrame")
	if not build.calcsTab or not build.calcsTab.mainOutput then
		return json.encode({ ok = false, dirty = true, error = "PoB2 could not calculate the build with this item." })
	end
	if slot.selItemId ~= item.id then
		return json.encode({ ok = false, dirty = true, error = "PoB2 did not keep the item in " .. slotName .. "." })
	end
	local xmlText = build:SaveDB("Path of Assistant")
	if type(xmlText) ~= "string" or xmlText == "" then
		return json.encode({ ok = false, dirty = true, error = "PoB2 could not save the build." })
	end

	local reloaded = json.decode(poa_load_build(xmlText))
	if not reloaded or not reloaded.ok then
		return json.encode({ ok = false, dirty = true, error = "PoB2 could not load the build it just saved." })
	end
	local stats, dpsStat = buildStats(currentBuild())
	return json.encode({
		ok = true,
		item = item.name,
		slot = slotName,
		replaced = replacedName,
		dps_stat = dpsStat,
		stats = stats,
		xml = xmlText,
	})
end

function poa_compare(itemText)
	local build = currentBuild()
	if not build or not build.itemsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local itemsTab = build.itemsTab
	local item = new("Item"):Item((itemText:gsub("\r\n", "\n")))
	if not item.base then
		return json.encode({ ok = false, error = "PoB2 could not read this item." })
	end

	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local useFullDPS = (calcBase and (calcBase.FullDPS or 0) > 0) or false
	local base = useFullDPS and calcFunc({ }, true) or calcBase

	local slots = { }
	for slotName, slot in pairs(itemsTab.slots) do
		if slotAccepts(build, item, slotName, slot) then
			local selItem = itemsTab.items[slot.selItemId]
			local override = { repSlotName = slotName, repItem = item }
			local output = calcFunc(override, useFullDPS)
			local stats = pickStats(output)
			stats.IgnoredResists = ignoredResists(build, output, override)
			slots[#slots + 1] = {
				slot = slotName,
				equipped = selItem and selItem.name or nil,
				stats = stats,
			}
		end
	end
	table.sort(slots, function(a, b) return a.slot < b.slot end)
	-- Mod lines PoB2 could not parse (shown red in PoB2): lets callers reject a bad translation
	local unsupported = { }
	for _, list in ipairs({ item.runeModLines, item.enchantModLines, item.implicitModLines, item.explicitModLines }) do
		for _, modLine in ipairs(list or { }) do
			if modLine.extra then
				unsupported[#unsupported + 1] = modLine.line
			end
		end
	end
	local baseStats = pickStats(base)
	baseStats.IgnoredResists = ignoredResists(build, base)
	return json.encode({
		ok = true,
		item = item.name,
		unsupported = unsupported,
		dps_stat = dpsStat(base, useFullDPS),
		base = baseStats,
		slots = slots,
	})
end

-- ---------------------------------------------------------------------------
-- Item ratings: what each equipped item gives, and the mods its base can roll
-- ---------------------------------------------------------------------------
local AUDIT_STAT_KEYS = { "ManaRegen", "LifeRegen" }

local function auditStats(output)
	local stats = pickStats(output)
	for _, key in ipairs(AUDIT_STAT_KEYS) do
		local v = output and output[key]
		if type(v) == "number" and v == v and v ~= math.huge and v ~= -math.huge then
			stats[key] = v
		end
	end
	return stats
end

-- Explicit mod lines as shown to the player: rolls resolved, no PoB2 markup
local function explicitLines(item)
	local lines = { }
	for _, modLine in ipairs(item.explicitModLines or { }) do
		if item:CheckModLineVariant(modLine) then
			local line = modLine.range and itemLib.applyRange(modLine.line, modLine.range, modLine.valueScalar) or modLine.line
			for part in line:gmatch("[^\n]+") do
				lines[#lines + 1] = part
			end
		end
	end
	return lines
end

-- "+N to Level of all ... Skills" as rolled, without the item's catalyst quality: items for sale
-- rarely have a catalyst, so the boosted number is not what a trade search should ask for
local function skillLevelLines(item)
	local lines = { }
	for _, modLine in ipairs(item.explicitModLines or { }) do
		if item:CheckModLineVariant(modLine) then
			local line = modLine.range and itemLib.applyRange(modLine.line, modLine.range, 1) or modLine.line
			for part in line:gmatch("[^\n]+") do
				if part:match("^%+%d+ to Level of all .*Skills$") then lines[#lines + 1] = part end
			end
		end
	end
	return lines
end

-- Prefixes and suffixes PoB2 says can spawn on this item's base
local function rollableMods(item)
	local mods = { }
	for modId, mod in pairs(item.affixes or { }) do
		if (mod.type == "Prefix" or mod.type == "Suffix") and item:GetModSpawnWeight(mod) > 0 then
			local lines = { }
			for _, line in ipairs(mod) do lines[#lines + 1] = line end
			mods[#mods + 1] = { id = modId, type = mod.type, affix = mod.affix, level = mod.level, group = mod.group, lines = lines }
		end
	end
	return mods
end

function poa_audit()
	local build = currentBuild()
	if not build or not build.itemsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local itemsTab = build.itemsTab
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local useFullDPS = (calcBase and (calcBase.FullDPS or 0) > 0) or false
	local base = useFullDPS and calcFunc({ }, true) or calcBase
	local weaponSet = build.calcsTab.mainEnv and build.calcsTab.mainEnv.weaponSet or itemsTab.activeItemSet.weaponSet

	local slots = { }
	for slotName, slot in pairs(itemsTab.slots) do
		local item = itemsTab.items[slot.selItemId]
		-- Equipment of the active weapon set only: no jewel sockets, no swap weapons
		if item and item.base and not slot.nodeId and not slot.inactive
			and (not slot.weaponSet or slot.weaponSet == weaponSet) then
			local entry = {
				slot = slotName,
				name = item.name,
				rarity = item.rarity,
				type = item.type,
				item_level = item.itemLevel,
				explicits = explicitLines(item),
				skill_levels = skillLevelLines(item),
				mods = rollableMods(item),
			}
			local ok, output = pcall(calcFunc, { repSlotName = slotName, repItem = nil }, useFullDPS)
			if ok and type(output) == "table" then
				entry.without = auditStats(output)
				entry.without.IgnoredResists = ignoredResists(build, output, { repSlotName = slotName, repItem = nil })
			end
			slots[#slots + 1] = entry
		end
	end
	table.sort(slots, function(a, b) return a.slot < b.slot end)
	local baseStats = auditStats(base)
	baseStats.IgnoredResists = ignoredResists(build, base)
	return json.encode({
		ok = true,
		level = build.characterLevel,
		dps_stat = dpsStat(base, useFullDPS),
		base = baseStats,
		slots = slots,
	})
end

-- The equipped item as a rare without explicit mods: same base, quality, runes and implicits
local function bareItemText(item)
	local out = { "Rarity: RARE", "Target", item.baseName }
	local keep = { ["Base Type Id"] = true, ["Quality"] = true, ["Sockets"] = true, ["Rune"] = true,
		["Item Level"] = true, ["Catalyst"] = true, ["CatalystQuality"] = true }
	local implicitsLeft
	for line in item:BuildRaw():gmatch("[^\n]+") do
		if implicitsLeft then
			if implicitsLeft <= 0 then break end
			implicitsLeft = implicitsLeft - 1
			out[#out + 1] = line
		else
			local count = line:match("^Implicits: (%d+)$")
			if count then
				implicitsLeft = tonumber(count)
				out[#out + 1] = line
			elseif keep[line:match("^([%a ]+): ") or ""] then
				out[#out + 1] = line
			end
		end
	end
	return table.concat(out, "\n")
end

-- Stats of the build with the item in one slot rebuilt from other explicit mods.
-- argText is JSON: { slot = "<PoB2 slot name>", variants = { { "<mod line>", ... }, ... } }.
-- Mod lines may hold ranges; "{range:0.5}" in front picks the roll. The loaded build is not changed.
function poa_try_mods(argText)
	local args = json.decode(argText)
	local build = currentBuild()
	if not build or not build.itemsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local slot = type(args) == "table" and build.itemsTab.slots[args.slot or ""]
	local item = slot and build.itemsTab.items[slot.selItemId]
	if not item or not item.base or type(args.variants) ~= "table" then
		return json.encode({ ok = false, error = "There is no item to try mods on in this slot." })
	end
	local bare = bareItemText(item)
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local useFullDPS = (calcBase and (calcBase.FullDPS or 0) > 0) or false
	-- Rollable mods never ignore a resistance, so one look without the item covers every variant
	local ignored
	local results = { }
	for i, lines in ipairs(args.variants) do
		results[i] = false
		local ok, output = pcall(function()
			local candidate = new("Item"):Item(bare .. (#lines > 0 and "\n" or "") .. table.concat(lines, "\n"))
			if not candidate.base then return nil end
			return calcFunc({ repSlotName = args.slot, repItem = candidate }, useFullDPS)
		end)
		if ok and type(output) == "table" then
			ignored = ignored or ignoredResists(build, output, { repSlotName = args.slot, repItem = nil })
			results[i] = auditStats(output)
			results[i].IgnoredResists = ignored
		end
	end
	return json.encode({ ok = true, results = results })
end

-- ---------------------------------------------------------------------------
-- Gems: what PoB2 knows about every gem, and what each skill of the build does
-- ---------------------------------------------------------------------------
local skillTypeNames = { }
for name, id in pairs(SkillType) do skillTypeNames[id] = name end

local function sortedTypeNames(types)
	local names = { }
	for id, on in pairs(types or { }) do
		if on and skillTypeNames[id] then names[#names + 1] = skillTypeNames[id] end
	end
	table.sort(names)
	return names
end

-- Skill types in PoB2's postfix order ("Attack", "Spell", "OR")
local function typeExpression(types)
	local names = { }
	for _, id in ipairs(types or { }) do names[#names + 1] = skillTypeNames[id] or tostring(id) end
	return names
end

-- The text of a gem's tooltip at one level and quality, from PoB2's own stat descriptions
local function gemEffectLines(gemData, level, quality)
	local lines, seen = { }, { }
	local function add(line)
		line = StripEscapes(tostring(line)):gsub("\n", " ")
		if line ~= "" and not seen[line] then
			seen[line] = true
			lines[#lines + 1] = line
		end
	end
	for index, effect in ipairs(gemData.grantedEffectList or { }) do
		local at = effect.levels[level] or effect.levels[1] or { }
		if index > 1 and effect.name and effect.name ~= gemData.name then add("[" .. effect.name .. "]") end
		if at.manaMultiplier and at.manaMultiplier ~= 0 then add(("Cost Multiplier: %d%%"):format(at.manaMultiplier + 100)) end
		if at.reservationMultiplier and at.reservationMultiplier ~= 0 then add(("Reservation Multiplier: %d%%"):format(at.reservationMultiplier + 100)) end
		if at.spiritReservationFlat then add(("%s: %g Spirit"):format(effect.support and "Additional Reservation" or "Reservation", at.spiritReservationFlat)) end
		if at.spiritReservationPercent then add(("Reservation: %g%% Spirit"):format(at.spiritReservationPercent)) end
		for _, res in ipairs(data.costs) do
			local cost = at.cost and at.cost[res.Resource]
			if cost and cost ~= 0 then add("Cost: " .. res.ResourceString:gsub("{0}", ("%g"):format(round(cost / res.Divisor, 2)))) end
		end
		if at.cooldown then add(("Cooldown Time: %.2f sec"):format(at.cooldown) .. ((at.storedUses or 1) > 1 and (" (%d uses)"):format(at.storedUses) or "")) end
		if at.attackSpeedMultiplier then add(("Attack Speed: %g%% of base"):format(100 + at.attackSpeedMultiplier)) end
		if at.baseMultiplier then add(("Attack Damage: %g%% of base"):format(round(at.baseMultiplier * 100, 1))) end
		if not effect.support and (effect.castTime or 0) > 0 and not (gemData.tags or { }).attack then add(("Cast Time: %.2f sec"):format(effect.castTime)) end
		if at.critChance then add(("Critical Hit Chance: %g%%"):format(at.critChance)) end
		for setIndex, set in ipairs(effect.statSets or { }) do
			-- A second part of the skill (its beam, its explosion...) repeats lines with other values
			if setIndex > 1 and (set.label or "") ~= "" then
				seen = { }
				add("[" .. set.label .. "]")
			end
			local ok, described = pcall(function()
				local stats = calcLib.buildSkillInstanceStats({ level = level, quality = quality or 0 }, effect, set, false)
				return (data.describeStats(stats, set.statDescriptionScope))
			end)
			if ok and type(described) == "table" then
				for _, line in ipairs(described) do add(line) end
			end
		end
	end
	return lines
end

function poa_gems()
	local gems = { }
	for id, gem in pairs(data.gems) do
		local effect = gem.grantedEffect
		if effect and not gem.uniqueTriggered then
			local support = effect.support and true or false
			local maxLevel = gem.naturalMaxLevel or 1
			local entry = {
				id = id, name = gem.name, support = support, type = gem.gemType, tags = gem.tagString,
				tier = gem.Tier, weapon = gem.weaponRequirements, description = effect.description,
				from_item = effect.fromItem and true or nil, lineage = effect.isLineage and true or nil,
				legacy = (gem.legacy or effect.legacy) and true or nil, hidden = effect.hidden and true or nil,
				str = gem.reqStr, dex = gem.reqDex, int = gem.reqInt, max_level = maxLevel,
				effects = gemEffectLines(gem, 1, 0),
			}
			if support then
				entry.require = typeExpression(effect.requireSkillTypes)
				entry.exclude = typeExpression(effect.excludeSkillTypes)
				entry.add_types = typeExpression(effect.addSkillTypes)
				entry.family = effect.gemFamily
				entry.ignore_minion = effect.ignoreMinionTypes and true or nil
				entry.gems_only = effect.supportGemsOnly and true or nil
			else
				entry.types = sortedTypeNames(effect.skillTypes)
				entry.minion_types = sortedTypeNames(effect.minionSkillTypes)
				entry.unsupportable = effect.cannotBeSupported and true or nil
				if maxLevel > 1 then entry.effects_max = gemEffectLines(gem, maxLevel, 0) end
			end
			gems[#gems + 1] = entry
		end
	end
	table.sort(gems, function(a, b) return a.name == b.name and a.id < b.id or a.name < b.name end)
	return json.encode({ ok = true, gems = gems })
end

local SKILL_STAT_KEYS = {
	"CombinedDPS", "TotalDPS", "TotalDotDPS", "AverageDamage", "Speed", "CritChance", "CritMultiplier", "HitChance",
	"BleedDPS", "IgniteDPS", "PoisonDPS", "ManaCost", "LifeCost", "Cooldown", "Duration", "AreaOfEffectRadiusMetres",
	"ProjectileCount", "PierceCount", "ChainMax", "ForkCountMax",
}

-- Every skill of the loaded build with its gems and what PoB2 calculates when it is the main skill.
-- The main skill is put back afterwards, so later compares see the build as it was loaded.
function poa_skills()
	local build = currentBuild()
	if not build or not build.skillsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local mainGroup = build.mainSocketGroup
	local skills = { }
	for index, group in ipairs(build.skillsTab.socketGroupList) do
		local entry = { index = index, main = index == mainGroup, enabled = group.enabled and true or false, source = group.source, gems = { } }
		for _, gem in ipairs(group.gemList) do
			local gemData = gem.gemData
			entry.gems[#entry.gems + 1] = {
				name = gemData and gemData.name or gem.nameSpec, level = gem.level, quality = gem.quality,
				enabled = gem.enabled and true or false, support = gemData and gemData.grantedEffect.support and true or false,
				description = gemData and gemData.grantedEffect.description or nil,
				effects = gemData and gemEffectLines(gemData, gem.level, gem.quality) or nil,
			}
		end
		if group.enabled then
			build.mainSocketGroup = index
			wipeGlobalCache()
			local ok, output = pcall(function() return (select(2, build.calcsTab.calcs.getMiscCalculator(build))) end)
			if ok and type(output) == "table" then
				entry.stats = { }
				for _, key in ipairs(SKILL_STAT_KEYS) do
					local v = output[key]
					if type(v) == "number" and v == v and v ~= 0 and math.abs(v) ~= math.huge then entry.stats[key] = v end
				end
			end
		end
		skills[#skills + 1] = entry
	end
	build.mainSocketGroup = mainGroup
	wipeGlobalCache()
	return json.encode({ ok = true, skills = skills })
end

-- Run Path of Building 2's own TradeQueryGenerator headlessly to produce the EXACT same
-- weighted trade2 query (30+ explicit/enchant/implicit/rune stat IDs, exact marginal weights,
-- baseline minWeight cutoff, and instant-buyout status) as the desktop Trader window.
local _poa_tqg
function poa_trade_query(argJson)
	local build = currentBuild()
	if not build or not build.itemsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local f = io.open("Data/QueryMods.lua", "r")
	if not f then
		return json.encode({ ok = false, error = "missing_query_mods" })
	end
	f:close()
	local okArg, args = pcall(json.decode, argJson or "{}")
	if not okArg or type(args) ~= "table" then args = { } end
	local slotName = args.slot or "Weapon 1"
	local slotObj = build.itemsTab.slots and build.itemsTab.slots[slotName]
	if not slotObj then
		return json.encode({ ok = false, error = "Unknown slot: " .. tostring(slotName) })
	end
	local statWeights = args.statWeights
	if type(statWeights) ~= "table" or #statWeights == 0 then
		statWeights = { { stat = "CombinedDPS", weightMult = 1.0 } }
	end
	local options = {
		statWeights = statWeights,
		includeCorrupted = args.includeCorrupted ~= false,
		includeRunes = args.includeRunes ~= false,
		includeMirrored = false,
		includeEldritch = false,
		maxLevel = args.maxLevel,
		maxPrice = args.maxPrice,
		maxPriceType = args.maxPriceType or "divine",
		sockets = args.sockets,
		jewelType = args.jewelType or "Any",
		requiredMods = args.requiredMods,
		blockedMods = args.blockedMods,
	}
	local origOpen = main and main.OpenPopup
	local origClose = main and main.ClosePopup
	local resultQuery, resultErr
	local ok, err = pcall(function()
		if main then
			main.OpenPopup = function() return { controls = { progressText = { label = "" } } } end
			main.ClosePopup = function() end
		end
		if not _poa_tqg then
			_poa_tqg = new("TradeQueryGenerator"):TradeQueryGenerator({ itemsTab = build.itemsTab, build = build })
		else
			_poa_tqg.itemsTab = build.itemsTab
		end
		-- 1 = "securable" (instant buyout), 2 = "available", 3 = "onlineleague", 4 = "online", 5 = "any"
		_poa_tqg.tradeTypeIndex = args.tradeTypeIndex or 1
		_poa_tqg.lastMaxPrice = nil
		_poa_tqg.lastMaxPriceTypeIndex = nil
		_poa_tqg.lastMaxLevel = nil
		_poa_tqg.requesterContext = { }
		_poa_tqg.requesterCallback = function(_, q, e)
			resultQuery = q
			resultErr = e
		end
		_poa_tqg:StartQuery(slotObj, options)
		if not _poa_tqg.calcContext or not _poa_tqg.calcContext.co then
			resultErr = "Slot is not supported for weighted trade query generation."
			return
		end
		local co = _poa_tqg.calcContext.co
		local guard = 0
		while coroutine.status(co) ~= "dead" and guard < 200000 do
			guard = guard + 1
			local stepOk, stepErr = coroutine.resume(co, _poa_tqg)
			if not stepOk then
				error("TradeQueryGenerator failed: " .. tostring(stepErr))
			end
		end
		_poa_tqg:FinishQuery()
	end)
	if main then
		main.OpenPopup = origOpen
		main.ClosePopup = origClose
	end
	if not ok then
		return json.encode({ ok = false, error = tostring(err) })
	end
	if resultErr or not resultQuery then
		return json.encode({ ok = false, error = tostring(resultErr or "No query generated.") })
	end
	local wg = resultQuery.stats and resultQuery.stats[1] or { }
	return json.encode({
		ok = true,
		query = resultQuery,
		stat_count = wg.filters and #wg.filters or 0,
		min_weight = wg.value and wg.value.min or nil,
		slot = slotName,
	})
end

-- Exact headless PoB2 passive tree respec / next-points optimizer.
-- Never permanently mutates spec.allocNodes or node.allocMode: evaluates candidate swaps
-- strictly via calcFunc({ addNodes = ..., removeNodes = ..., weaponSet = ws }) overrides
-- and restores any temporary allocMode edits inside pcall.
function poa_passive_respec(argJson)
	local build = currentBuild()
	if not build or not build.spec or not build.calcsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local okArg, args = pcall(json.decode, argJson or "{}")
	if not okArg or type(args) ~= "table" then args = { } end

	local mode = args.mode == "next" and "next" or "respec"
	local points = math.floor(tonumber(args.points) or 5)
	if points < 1 then points = 1 end
	if points > 12 then points = 12 end
	local reqWs = math.floor(tonumber(args.weaponSet) or 0)
	if reqWs ~= 1 and reqWs ~= 2 then reqWs = 0 end
	local goal = args.goal or "no_loss"
	if goal ~= "dps" and goal ~= "ehp" then goal = "no_loss" end
	local lockKeystones = args.lockKeystones ~= false

	local lockedIds = { }
	if type(args.lockedIds) == "table" then
		for _, id in ipairs(args.lockedIds) do
			local num = tonumber(id)
			if num then lockedIds[num] = true end
		end
	end
	local preferredIds = { }
	if type(args.preferredIds) == "table" then
		for _, id in ipairs(args.preferredIds) do
			local num = tonumber(id)
			if num then preferredIds[num] = true end
		end
	end

	local spec = build.spec
	spec:BuildAllDependsAndPaths()
	local activeWs = build.calcsTab.mainEnv and build.calcsTab.mainEnv.weaponSet or 1
	local ws = reqWs > 0 and reqWs or activeWs

	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	if not calcFunc or not calcBase then
		return json.encode({ ok = false, error = "PoB2 calculator unavailable." })
	end
	local useFullDPS = (calcBase.FullDPS or 0) > 0
	local dpsKey = dpsStat(calcBase, useFullDPS)

	local okBase, baseOut = pcall(calcFunc, { weaponSet = ws }, useFullDPS)
	if not okBase or not baseOut then
		return json.encode({ ok = false, error = "Could not compute baseline stats." })
	end
	local baseStats = pickStats(baseOut)
	local baseDps = baseStats[dpsKey] or 0
	local baseEhp = baseStats.TotalEHP or 0

	local function pctDelta(before, after)
		if before and before > 0 then
			return ((after or 0) / before - 1) * 100
		end
		return 0
	end

	local function nodeInfo(node, overrideMode)
		local m = overrideMode
		if m == nil then m = node.allocMode or 0 end
		return {
			id = tostring(node.id),
			name = node.dn or node.name or tostring(node.id),
			type = node.type or "Normal",
			alloc_mode = m,
		}
	end

	local function canAllocInWs(node, targetWs)
		if targetWs == 0 then return true end
		if node.ascendancyName or node.type == "Keystone" or node.type == "Socket" or node.containJewelSocket then
			return false
		end
		return true
	end

	local function checkRails(after)
		-- Resistances: never drop a capped res below 75, never lower an already-uncapped res
		for _, rk in ipairs({ "FireResist", "ColdResist", "LightningResist", "ChaosResist" }) do
			local b = baseStats[rk]
			local a = after[rk]
			if type(b) == "number" and type(a) == "number" then
				if rk ~= "ChaosResist" and b >= 75 and a < 75 then return false end
				if (rk == "ChaosResist" or b < 75) and a < b - 0.01 then return false end
			end
		end
		-- Spirit: never worsen negative unreserved spirit or create a new deficit
		local bSp = baseStats.SpiritUnreserved
		local aSp = after.SpiritUnreserved
		if type(bSp) == "number" and type(aSp) == "number" then
			if bSp < 0 and aSp < bSp - 0.01 then return false end
			if bSp >= 0 and aSp < 0 then return false end
		end
		-- Attributes: never introduce a new req deficit or worsen an existing one
		for _, pair in ipairs({ { "Str", "ReqStr" }, { "Dex", "ReqDex" }, { "Int", "ReqInt" } }) do
			local ak, rk = pair[1], pair[2]
			local bCur, bReq = baseStats[ak] or 0, baseStats[rk] or 0
			local aCur, aReq = after[ak] or 0, after[rk] or 0
			if aCur < aReq then
				local bDef = math.max(0, bReq - bCur)
				local aDef = aReq - aCur
				if aDef > bDef + 0.01 then return false end
			end
		end
		return true
	end

	local function scoreGoal(dpsPct, ehpPct, isPreferred)
		if goal == "no_loss" then
			if dpsPct < -0.05 or ehpPct < -0.05 then return nil end
			if (dpsPct + ehpPct) <= 0.05 then return nil end
			return (dpsPct + ehpPct) + (isPreferred and 15 or 0)
		elseif goal == "dps" then
			if dpsPct <= 0.05 or ehpPct < -2.0 then return nil end
			return (1.5 * dpsPct + 0.5 * ehpPct) + (isPreferred and 15 or 0)
		else
			if ehpPct <= 0.05 or dpsPct < -2.0 then return nil end
			return (0.5 * dpsPct + 1.5 * ehpPct) + (isPreferred and 15 or 0)
		end
	end

	local function evalDelta(addList, removeList)
		local addSet = { }
		local remSet = { }
		local savedModes = { }
		for _, n in ipairs(addList) do
			addSet[n] = true
			savedModes[n] = n.allocMode
			if reqWs > 0 and canAllocInWs(n, reqWs) then
				n.allocMode = reqWs
			else
				n.allocMode = 0
			end
		end
		for _, n in ipairs(removeList) do
			remSet[n] = true
		end
		local ok, out = pcall(calcFunc, { addNodes = addSet, removeNodes = remSet, weaponSet = ws }, useFullDPS)
		for n, oldMode in pairs(savedModes) do
			n.allocMode = oldMode
		end
		if not ok or not out then return nil end
		return pickStats(out)
	end

	-- Collect unallocated reachable candidate targets (preferred guide nodes first, then closest)
	local candidates = { }
	for _, node in pairs(spec.nodes) do
		if not node.alloc
			and not node.ascendancyName
			and not node.isFreeAllocate
			and (node.type == "Notable" or node.type == "Keystone" or node.type == "Socket")
			and node.path
			and node.pathDist
			and node.pathDist >= 1
			and node.pathDist <= points
			and canAllocInWs(node, reqWs)
		then
			local revPath = { }
			for i = #node.path, 1, -1 do
				revPath[#revPath + 1] = node.path[i]
			end
			if #revPath >= 1 and #revPath <= points then
				local pref = preferredIds[node.id] and true or false
				candidates[#candidates + 1] = {
					node = node,
					path = revPath,
					root = node.pathRoot,
					dist = #revPath,
					preferred = pref,
				}
			end
		end
	end
	table.sort(candidates, function(a, b)
		if a.preferred ~= b.preferred then return a.preferred end
		if a.dist ~= b.dist then return a.dist < b.dist end
		return (a.node.id or 0) < (b.node.id or 0)
	end)

	local maxTargets = mode == "next" and 80 or 40
	if #candidates > maxTargets then
		local trimmed = { }
		for i = 1, maxTargets do trimmed[i] = candidates[i] end
		candidates = trimmed
	end

	local function serializeList(list, overrideMode)
		local out = { }
		for i, n in ipairs(list) do
			local info = nodeInfo(n, overrideMode)
			info.step = i
			out[#out + 1] = info
		end
		return out
	end

	if mode == "next" then
		local results = { }
		for _, cand in ipairs(candidates) do
			local after = evalDelta(cand.path, { })
			if after and checkRails(after) then
				local dPct = pctDelta(baseDps, after[dpsKey] or 0)
				local ePct = pctDelta(baseEhp, after.TotalEHP or 0)
				local sc = scoreGoal(dPct, ePct, cand.preferred)
				if sc then
					results[#results + 1] = {
						target_id = tostring(cand.node.id),
						target_name = cand.node.dn or cand.node.name or tostring(cand.node.id),
						target_type = cand.node.type or "Notable",
						guide_aligned = cand.preferred,
						remove_nodes = { },
						add_nodes = serializeList(cand.path, reqWs),
						points_refunded = 0,
						points_added = #cand.path,
						net_points = #cand.path,
						weapon_set = reqWs,
						dps_pct = math.floor(dPct * 100 + 0.5) / 100,
						ehp_pct = math.floor(ePct * 100 + 0.5) / 100,
						score = math.floor((sc / #cand.path) * 100 + 0.5) / 100,
						before = baseStats,
						after = after,
					}
				end
			end
		end
		table.sort(results, function(a, b) return a.score > b.score end)
		local top = { }
		for i = 1, math.min(5, #results) do top[i] = results[i] end
		return json.encode({
			ok = true,
			mode = "next",
			weapon_set = reqWs,
			calc_weapon_set = ws,
			goal = goal,
			dps_stat = dpsKey,
			base = baseStats,
			evaluated_branches = 0,
			evaluated_targets = #candidates,
			recommendations = top,
		})
	end

	-- RESPEC MODE: Step A — Find weakest connected refundable branches via node.depends
	local seenSigs = { }
	local branches = { }
	for _, node in pairs(spec.allocNodes) do
		local nMode = node.allocMode or 0
		if not node.ascendancyName
			and node.type ~= "ClassStart"
			and node.type ~= "AscendClassStart"
			and node.type ~= "Socket"
			and not node.isFreeAllocate
			and (not lockKeystones or node.type ~= "Keystone")
			and nMode == reqWs
			and type(node.depends) == "table"
			and #node.depends >= 1
			and #node.depends <= points
		then
			local okBranch = true
			local ids = { }
			for _, dep in ipairs(node.depends) do
				local dMode = dep.allocMode or 0
				if lockedIds[dep.id]
					or dep.ascendancyName
					or dep.type == "ClassStart"
					or dep.type == "AscendClassStart"
					or dep.type == "Socket"
					or dep.isFreeAllocate
					or (lockKeystones and dep.type == "Keystone")
					or dMode ~= reqWs
				then
					okBranch = false
					break
				end
				ids[#ids + 1] = dep.id
			end
			if okBranch then
				table.sort(ids)
				local sig = table.concat(ids, ",")
				if not seenSigs[sig] then
					seenSigs[sig] = true
					branches[#branches + 1] = {
						nodes = node.depends,
						idSet = { },
						size = #node.depends,
						root = node,
					}
					for _, id in ipairs(ids) do
						branches[#branches].idSet[id] = true
					end
				end
			end
		end
	end
	table.sort(branches, function(a, b)
		if a.size ~= b.size then return a.size < b.size end
		return (a.root.id or 0) < (b.root.id or 0)
	end)
	if #branches > 50 then
		local trimmed = { }
		for i = 1, 50 do trimmed[i] = branches[i] end
		branches = trimmed
	end

	local scoredBranches = { }
	for _, br in ipairs(branches) do
		local after = evalDelta({ }, br.nodes)
		if after then
			local dLoss = math.max(0, -pctDelta(baseDps, after[dpsKey] or 0))
			local eLoss = math.max(0, -pctDelta(baseEhp, after.TotalEHP or 0))
			scoredBranches[#scoredBranches + 1] = {
				br = br,
				lossPerPt = (dLoss + eLoss) / br.size,
			}
		end
	end
	table.sort(scoredBranches, function(a, b) return a.lossPerPt < b.lossPerPt end)
	local weakBranches = { }
	for i = 1, math.min(12, #scoredBranches) do weakBranches[i] = scoredBranches[i].br end

	-- Step B — Score reachable add targets individually to pick top 12
	local scoredTargets = { }
	for _, cand in ipairs(candidates) do
		local after = evalDelta(cand.path, { })
		if after then
			local dGain = pctDelta(baseDps, after[dpsKey] or 0)
			local eGain = pctDelta(baseEhp, after.TotalEHP or 0)
			local w = (goal == "dps") and (1.5 * dGain + 0.5 * eGain)
				or ((goal == "ehp") and (0.5 * dGain + 1.5 * eGain) or (dGain + eGain))
			if cand.preferred then w = w + 15 end
			scoredTargets[#scoredTargets + 1] = {
				cand = cand,
				gainPerPt = w / cand.dist,
			}
		end
	end
	table.sort(scoredTargets, function(a, b) return a.gainPerPt > b.gainPerPt end)
	local topTargets = { }
	for i = 1, math.min(12, #scoredTargets) do topTargets[i] = scoredTargets[i].cand end

	-- Step C — Exact combined swap evaluation (guaranteeing connectivity & safety rails)
	local swaps = { }
	local evalCount = 0
	for _, br in ipairs(weakBranches) do
		for _, cand in ipairs(topTargets) do
			if cand.dist <= br.size and evalCount < 45 then
				-- Ensure addPath anchor is not inside the refunded branch (preserves tree connectivity)
				local connected = true
				if cand.root and br.idSet[cand.root.id] then
					connected = false
				end
				if connected then
					for _, n in ipairs(cand.path) do
						if br.idSet[n.id] then
							connected = false
							break
						end
					end
				end
				if connected then
					evalCount = evalCount + 1
					local after = evalDelta(cand.path, br.nodes)
					if after and checkRails(after) then
						local dPct = pctDelta(baseDps, after[dpsKey] or 0)
						local ePct = pctDelta(baseEhp, after.TotalEHP or 0)
						local sc = scoreGoal(dPct, ePct, cand.preferred)
						if sc then
							swaps[#swaps + 1] = {
								target_id = tostring(cand.node.id),
								target_name = cand.node.dn or cand.node.name or tostring(cand.node.id),
								target_type = cand.node.type or "Notable",
								guide_aligned = cand.preferred,
								remove_nodes = serializeList(br.nodes, nil),
								add_nodes = serializeList(cand.path, reqWs),
								points_refunded = br.size,
								points_added = cand.dist,
								net_points = cand.dist - br.size,
								weapon_set = reqWs,
								dps_pct = math.floor(dPct * 100 + 0.5) / 100,
								ehp_pct = math.floor(ePct * 100 + 0.5) / 100,
								score = math.floor(sc * 100 + 0.5) / 100,
								before = baseStats,
								after = after,
							}
						end
					end
				end
			end
		end
	end
	table.sort(swaps, function(a, b) return a.score > b.score end)
	local topSwaps = { }
	local seenTarget = { }
	for _, sw in ipairs(swaps) do
		if not seenTarget[sw.target_id] then
			seenTarget[sw.target_id] = true
			topSwaps[#topSwaps + 1] = sw
			if #topSwaps >= 3 then break end
		end
	end

	return json.encode({
		ok = true,
		mode = "respec",
		weapon_set = reqWs,
		calc_weapon_set = ws,
		goal = goal,
		dps_stat = dpsKey,
		base = baseStats,
		evaluated_branches = #branches,
		evaluated_targets = #candidates,
		evaluated_swaps = evalCount,
		recommendations = topSwaps,
	})
end

-- Exact headless PoB2 evaluation for an arbitrary custom add/remove passive diff.
-- Never mutates spec.allocNodes or node.allocMode permanently.
function poa_passive_eval(argJson)
	local build = currentBuild()
	if not build or not build.spec or not build.calcsTab then
		return json.encode({ ok = false, error = "No build loaded." })
	end
	local okArg, args = pcall(json.decode, argJson or "{}")
	if not okArg or type(args) ~= "table" then args = { } end

	local reqWs = math.floor(tonumber(args.weaponSet) or 0)
	if reqWs ~= 1 and reqWs ~= 2 then reqWs = 0 end

	local spec = build.spec
	local activeWs = build.calcsTab.mainEnv and build.calcsTab.mainEnv.weaponSet or 1
	local ws = reqWs > 0 and reqWs or activeWs

	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	if not calcFunc or not calcBase then
		return json.encode({ ok = false, error = "PoB2 calculator unavailable." })
	end
	local useFullDPS = (calcBase.FullDPS or 0) > 0
	local dpsKey = dpsStat(calcBase, useFullDPS)

	local okBase, baseOut = pcall(calcFunc, { weaponSet = ws }, useFullDPS)
	if not okBase or not baseOut then
		return json.encode({ ok = false, error = "Could not compute baseline stats." })
	end
	local baseStats = pickStats(baseOut)

	local addSet = { }
	local remSet = { }
	local savedModes = { }
	if type(args.addIds) == "table" then
		for _, id in ipairs(args.addIds) do
			local node = spec.nodes[tonumber(id)]
			if node then
				addSet[node] = true
				savedModes[node] = node.allocMode
				if reqWs > 0 and not node.ascendancyName and node.type ~= "Keystone" and node.type ~= "Socket" and not node.containJewelSocket then
					node.allocMode = reqWs
				else
					node.allocMode = 0
				end
			end
		end
	end
	if type(args.removeIds) == "table" then
		for _, id in ipairs(args.removeIds) do
			local node = spec.nodes[tonumber(id)]
			if node then
				remSet[node] = true
			end
		end
	end

	local okEval, afterOut = pcall(calcFunc, { addNodes = addSet, removeNodes = remSet, weaponSet = ws }, useFullDPS)
	for node, oldMode in pairs(savedModes) do
		node.allocMode = oldMode
	end
	if not okEval or not afterOut then
		return json.encode({ ok = false, error = "Could not evaluate custom passive diff." })
	end
	local afterStats = pickStats(afterOut)
	local function pctDelta(before, after)
		if before and before > 0 then return ((after or 0) / before - 1) * 100 end
		return 0
	end
	local dpsPct = pctDelta(baseStats[dpsKey] or 0, afterStats[dpsKey] or 0)
	local ehpPct = pctDelta(baseStats.TotalEHP or 0, afterStats.TotalEHP or 0)

	return json.encode({
		ok = true,
		dps_stat = dpsKey,
		weapon_set = reqWs,
		calc_weapon_set = ws,
		dps_pct = math.floor(dpsPct * 100 + 0.5) / 100,
		ehp_pct = math.floor(ehpPct * 100 + 0.5) / 100,
		before = baseStats,
		after = afterStats,
	})
end
