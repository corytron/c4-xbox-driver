-- Ported from corytron/c4-appletv-companion@4f065da .luacheckrc, with this
-- project's driver file and module paths.
--
-- Controller drivers run Lua 5.1 semantics (LuaJIT holds drivers to the Lua 5.1
-- language standard [verified: Fundamentals 7_driverworks_and_luajit/_1-OS3LUAJIT.md]).
-- tools/check.sh lints src, tests and tools with this file; tools has no section
-- of its own, so any Lua there gets the defaults below.
std = "lua51"
max_line_length = 120

-- Globals the DriverWorks runtime provides to every driver.
read_globals = {
	"C4",
	"Properties",
	"Variables",
	"C4SystemEvents",
}

-- Entry points keep DriverWorks' documented signatures (nPort, tParams), used or not.
files["src/xbox_series_x/driver.lua"] = {
	ignore = { "212" },
	-- DriverWorks entry points are globals the controller calls by name; the
	-- driver defines the ones it needs.
	globals = {
		"OnDriverInit", "OnDriverLateInit", "OnDriverDestroyed", "OnDriverRemovedFromProject",
		"ExecuteCommand", "OnPropertyChanged", "ReceivedFromProxy", "OnBindingChanged", "OnBindingValidate",
		"OnSystemEvent", "TestCondition", "ReceivedFromNetwork", "OnNetworkBindingChanged", "OnWatchedVariableChanged",
		"OnConnectionStatusChanged", "OnServerDataIn",
	},
}

-- xbox/sg.lua's readers advance the cursor after every field, so the last advance is
-- never read; dropping it would change the parser's shape, not its behaviour (style only).
files["src/xbox_series_x/xbox/sg.lua"] = {
	ignore = { "311" },
}

-- The reference vectors are data, one per line.
files["tests/fixtures"] = {
	max_line_length = false,
}

-- driver_spec.lua dofile()s driver.lua, which defines the DriverWorks entry points as globals.
files["tests/spec/driver_spec.lua"] = {
	globals = { "OnDriverLateInit", "OnDriverDestroyed", "OnWatchedVariableChanged", "ReceivedFromProxy", "ExecuteCommand" },
}
files["tests/spec/driver_devloop_spec.lua"] = {
	globals = { "OnDriverLateInit", "OnPropertyChanged" },
}

files["tests"] = {
	-- Spec stubs mirror real signatures and scenario tables, with unused arguments and long literals.
	ignore = { "212", "631" },
	std = "+busted",
	globals = { "C4", "Properties" },
	-- The fake C4 methods mirror the real colon-call signatures.
	self = false,
}

-- VM research scripts (docs/scaffold-design.md section 6: kept as recorded, lint only). The controller
-- probe was pasted into Composer's Lua tab, so its lines stay whole; it checks for LuaJIT's jit global.
files["tools/controller_probe_sg.lua"] = { max_line_length = false, read_globals = { "jit" } }
files["tools/sg_lua_remote.lua"] = { max_line_length = false }
