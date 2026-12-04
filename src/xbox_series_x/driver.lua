-- Copyright 2026 Cory Fair. A simple media source: it carries no control of
-- the console; Control4 routes the receiver/display to its HDMI output when
-- the Xbox is selected as a room's source.

local PROXY = 5001

function OnDriverLateInit()
	C4:UpdateProperty("Driver Version", C4:GetDriverConfigInfo("version"))
end

function ReceivedFromProxy(idBinding, strCommand, tParams)
	if idBinding ~= PROXY then return end
	-- No command reaches the console; acknowledge the ones the room sends so
	-- the media player proxy never waits on them.
	if strCommand == "ON" or strCommand == "OFF" then
		return
	end
end
