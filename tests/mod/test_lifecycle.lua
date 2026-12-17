local Harness = dofile("tests/mod/lifecycle_harness.lua")

local function fresh(settings)
    os.execute("rm -rf /tmp/timebox-lifecycle")
    local h = Harness.new()
    if settings then
        for key, value in pairs(settings) do
            h.settings[key] = value
        end
    end
    return h.load()
end

-- Configured device ID must be sent with start requests.
do
    local h = fresh({["timebox.device_id"] = "kuba-pc"})
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 20, heartbeat_seconds = 30}},
    }
    h.join("singleplayer")
    assert(h.http.requests[1].data.device_id == "kuba-pc")
end

-- Without a configured device ID, the generated client ID is used.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 20, heartbeat_seconds = 30}},
    }
    h.join("kid1")
    assert(type(h.http.requests[1].data.device_id) == "string")
    assert(#h.http.requests[1].data.device_id > 0)
end

-- The next heartbeat after "1 second left" must wait one second, then do the
-- final heartbeat and kick. It must not kick immediately.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 20, heartbeat_seconds = 30}},
        {succeeded = true, code = 200, data = {remaining_seconds = 1, stop = false}},
        {succeeded = true, code = 200, data = {remaining_seconds = 0, stop = true}},
    }
    h.join("kid1")
    assert(h.next_delay() == 20, "start should schedule 20s, got " .. tostring(h.next_delay()))
    h.run_next()
    assert(#h.kicks == 0, "must not kick while one second remains")
    assert(h.next_delay() == 1, "final heartbeat should be scheduled in 1s, got " .. tostring(h.next_delay()))
    h.run_next()
    assert(#h.kicks == 1, "must kick after the final stop")
end

-- A stale 410 must settle the old session with its elapsed time before
-- starting a new one.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30}},
        {succeeded = true, code = 410, data = {error = "session_closed", close_reason = "stale"}},
        {succeeded = true, code = 200, data = {remaining_seconds = 100, charged_seconds = 30}},
        {succeeded = true, code = 201, data = {session_id = "s2", remaining_seconds = 70, heartbeat_seconds = 30}},
    }
    h.join("kid1")
    h.run_next()
    assert(#h.http.requests == 4, "expected start, heartbeat, end, start; got " .. #h.http.requests)
    assert(h.http.requests[3].url:match("/end$"), "third request must be the old session end")
    assert(h.http.requests[3].data.reported_elapsed_seconds > 0, "end must report elapsed time")
    assert(h.http.requests[4].url:match("/sessions$"), "fourth request must be the new start")
    assert(h.next_delay() ~= nil, "new session should schedule a heartbeat")
end

-- A failed heartbeat due to lost network must stop gameplay immediately.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30}},
        {succeeded = false, timeout = true},
    }
    h.join("kid1")
    assert(h.next_delay() == 30)
    h.run_next()
    assert(#h.kicks == 1, "heartbeat timeout must kick immediately")
    assert(h.next_delay() == nil, "kicked player must not schedule another heartbeat")
end

-- A server error on heartbeat must also stop gameplay immediately.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30}},
        {succeeded = true, code = 503, data = {error = "service_unavailable"}},
    }
    h.join("kid1")
    h.run_next()
    assert(#h.kicks == 1, "heartbeat server error must kick immediately")
    assert(h.next_delay() == nil, "kicked player must not schedule another heartbeat")
end

-- If settling a stale session fails due to network, stop gameplay.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30}},
        {succeeded = true, code = 410, data = {error = "session_closed", close_reason = "stale"}},
        {succeeded = false, timeout = true},
    }
    h.join("kid1")
    h.run_next()
    assert(#h.kicks == 1, "failed stale recovery must kick immediately")
    assert(h.next_delay() == nil, "kicked player must not schedule another heartbeat")
end

-- If the stale restart start fails with a network error, stop gameplay.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30}},
        {succeeded = true, code = 410, data = {error = "session_closed", close_reason = "stale"}},
        {succeeded = true, code = 200, data = {remaining_seconds = 100, charged_seconds = 30}},
        {succeeded = false, timeout = true},
    }
    h.join("kid1")
    h.run_next()
    assert(#h.kicks == 1, "network failure during stale restart must kick")
    assert(h.next_delay() == nil, "kicked stale session must not schedule a retry")
end

-- Joining and leaving while the start request is in flight must not leave a
-- heartbeat loop running for an offline player.
do
    local h = fresh()
    h.http.manual = true
    h.join("kid1")
    assert(#h.http.pending == 1, "start request should be pending")
    h.leave("kid1")
    h.http.respond({
        succeeded = true,
        code = 201,
        data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30},
    })
    assert(#h.http.pending == 1, "offline start should immediately end the session")
    assert(h.http.requests[#h.http.requests].url:match("/end$"), "last request must be end")
    assert(h.next_delay() == nil, "no heartbeat should be scheduled for an offline player")
end

-- Real-time mode reports wall-clock elapsed even when the Luanti game clock is
-- accelerated.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30, time_mode = "real"}},
        {succeeded = true, code = 200, data = {remaining_seconds = 70, stop = false, time_mode = "real"}},
    }
    h.join("kid1")
    h.now_us = h.now_us + 999 * 1000000
    h.run_next()
    local heartbeat = h.http.requests[2]
    assert(heartbeat.url:match("/heartbeat$"), "expected heartbeat request")
    assert(heartbeat.data.reported_elapsed_seconds == 30,
        "real mode must report wall elapsed, got " .. tostring(heartbeat.data.reported_elapsed_seconds))
end

-- Game-clock mode reports the accelerated game-clock elapsed time.
do
    local h = fresh()
    h.http.queue = {
        {succeeded = true, code = 201, data = {session_id = "s1", remaining_seconds = 100, heartbeat_seconds = 30, time_mode = "game"}},
        {succeeded = true, code = 200, data = {remaining_seconds = 20, stop = false, time_mode = "game"}},
    }
    h.join("kid1")
    h.now_us = h.now_us + 50 * 1000000
    h.run_next()
    local heartbeat = h.http.requests[2]
    assert(heartbeat.data.reported_elapsed_seconds == 80,
        "game mode must report game elapsed, got " .. tostring(heartbeat.data.reported_elapsed_seconds))
end
