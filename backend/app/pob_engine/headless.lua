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

local l_require = require
function require(name)
	if name == "lcurl.safe" or name == "lcurl" then return nil end
	return l_require(name)
end

dofile("Launch.lua")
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
	"Life", "EnergyShield", "Mana", "Spirit", "Armour", "Evasion",
	"FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"TotalEHP",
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
	return stats
end

local function currentBuild()
	return mainObject.main.modes["BUILD"]
end

function poa_load_build(xmlText)
	mainObject.main:SetMode("BUILD", false, "Path of Assistant", xmlText)
	runCallback("OnFrame")
	local build = currentBuild()
	if not build or not build.calcsTab or not build.calcsTab.mainOutput then
		return json.encode({ ok = false, error = "PoB2 could not calculate this build." })
	end
	return json.encode({ ok = true, stats = pickStats(build.calcsTab.mainOutput) })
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
	local weaponSet = build.calcsTab.mainEnv and build.calcsTab.mainEnv.weaponSet or itemsTab.activeItemSet.weaponSet

	local slots = { }
	for slotName, slot in pairs(itemsTab.slots) do
		if itemsTab:IsItemValidForSlot(item, slotName) and not slot.inactive
			and (not slot.weaponSet or slot.weaponSet == weaponSet)
			and (slot.weaponSet or slot.shown()) then
			local selItem = itemsTab.items[slot.selItemId]
			local output = calcFunc({ repSlotName = slotName, repItem = item }, useFullDPS)
			slots[#slots + 1] = {
				slot = slotName,
				equipped = selItem and selItem.name or nil,
				stats = pickStats(output),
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
	return json.encode({
		ok = true,
		item = item.name,
		unsupported = unsupported,
		dps_stat = useFullDPS and "FullDPS" or "CombinedDPS",
		base = pickStats(base),
		slots = slots,
	})
end
