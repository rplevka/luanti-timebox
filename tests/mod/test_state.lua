os.execute("rm -rf /tmp/timebox-test-state")

local State = dofile("mod/timebox/state.lua")
local core = dofile("tests/mod/stub_core.lua").new()
local state = State.new(core, "/tmp/timebox-test-state")

assert(state.get_client_id() == state.get_client_id())
assert(#state.get_client_id() > 0)

state.write_pending("kid1", {
    session_id = "abc",
    reported_elapsed_seconds = 12,
})
local pending = state.read_pending("kid1")
assert(pending.session_id == "abc")
assert(pending.reported_elapsed_seconds == 12)

state.clear_pending("kid1")
assert(state.read_pending("kid1") == nil)

state.write_pending("kid/../1", {session_id = "safe"})
assert(state.read_pending("kid/../1").session_id == "safe")
state.clear_pending("kid/../1")
