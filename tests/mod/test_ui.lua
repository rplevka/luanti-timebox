local now = 1000
local wall_now = 5000000
local original_os_time = os.time
os.time = function(t)
    if t == nil then
        return wall_now
    end
    return original_os_time(t)
end
local jobs = {}
local player = {huds = {}}

function player:get_player_name()
    return "kid1"
end

function player:hud_add(definition)
    table.insert(self.huds, definition)
    return #self.huds
end

function player:hud_change(id, key, value)
    self.huds[id][key] = value
end

_G.core = {
    get_player_by_name = function(name)
        if name == "kid1" then
            return player
        end
        return nil
    end,
    chat_send_player = function()
    end,
    get_us_time = function()
        return now
    end,
    after = function(delay, fn)
        local job = {delay = delay, fn = fn, cancelled = false}
        function job:cancel()
            self.cancelled = true
        end
        table.insert(jobs, job)
        return job
    end,
}
_G.DIR_DELIM = "/"

local UI = dofile("mod/timebox/ui.lua")

local function latest()
    return player.huds[#player.huds]
end

local function run_next()
    while #jobs > 0 do
        local job = table.remove(jobs, 1)
        if not job.cancelled then
            now = now + math.floor(job.delay * 1000000)
            job.fn()
            return
        end
    end
end

-- Normal countdown: white, updates every second.
UI.update_hud("kid1", 3600, "game")
assert(latest().text == "Time left: 60:00", latest().text)
assert(latest().number == 0xFFFFFF)
run_next()
assert(latest().text == "Time left: 59:59", latest().text)
assert(latest().number == 0xFFFFFF)

-- Last 10 minutes: reddish and still counting.
UI.clear("kid1")
UI.update_hud("kid1", 599, "game")
assert(latest().text == "Time left: 9:59", latest().text)
assert(latest().number == 0xFF5555, string.format("%x", latest().number))

-- Last minute: pulse between red and white.
UI.clear("kid1")
UI.update_hud("kid1", 59, "game")
local first = latest().number
assert(first == 0xFF2020 or first == 0xFFFFFF)
run_next()
local second = latest().number
assert(second ~= first, "last-minute color must pulse")
assert(second == 0xFF2020 or second == 0xFFFFFF)
run_next()
assert(latest().number == first, "pulse must return to the first color")

-- Real-time mode uses wall clock, so accelerated game time does not speed up
-- the countdown.
UI.clear("kid1")
wall_now = 5000000
now = 1000
UI.update_hud("kid1", 300, "real")
assert(latest().text == "Time left: 5:00", latest().text)
now = now + 50000000
run_next()
assert(latest().text == "Time left: 5:00", "game clock must not affect real countdown: " .. latest().text)
wall_now = wall_now + 2
run_next()
assert(latest().text == "Time left: 4:58", "wall clock must drive real countdown: " .. latest().text)
