local M = {}

local states = {}

local WHITE = 0xFFFFFF
local WARN = 0xFF5555
local PULSE_RED = 0xFF2020
local PULSE_LIGHT = 0xFFFFFF

local function hud_color(remaining, pulse)
    if remaining <= 60 then
        return pulse and PULSE_LIGHT or PULSE_RED
    elseif remaining <= 600 then
        return WARN
    end
    return WHITE
end

local function hud_text(remaining)
    local seconds = math.max(0, math.floor(remaining))
    return string.format(
        "Time left: %d:%02d", math.floor(seconds / 60), seconds % 60
    )
end

local function apply_hud(player, state, remaining)
    local text = hud_text(remaining)
    local color = hud_color(remaining, state.pulse)
    if state.hud_id then
        player:hud_change(state.hud_id, "text", text)
        player:hud_change(state.hud_id, "number", color)
    else
        state.hud_id = player:hud_add({
            hud_elem_type = "text",
            position = {x = 0.5, y = 0},
            offset = {x = 0, y = 8},
            text = text,
            alignment = {x = 0, y = 0},
            number = color,
            scale = {x = 1, y = 1},
        })
    end
end

local function now_us(state)
    if state.time_mode == "game" then
        return core.get_us_time()
    end
    return os.time() * 1000000
end

local function tick(name)
    local state = states[name]
    if not state then
        return
    end
    local player = core.get_player_by_name(name)
    if not player then
        M.clear(name)
        return
    end

    local remaining = math.max(
        0, math.floor((state.deadline_us - now_us(state)) / 1000000)
    )
    state.remaining = remaining

    local delay = 1
    if remaining <= 60 then
        state.pulse = not state.pulse
        delay = 0.5
    else
        state.pulse = false
    end

    apply_hud(player, state, remaining)
    M.notify(name, remaining)

    local job = core.after(delay, function()
        tick(name)
    end)
    job.is_ui_tick = true
    state.job = job
end

function M.update_hud(name, remaining, time_mode)
    local player = core.get_player_by_name(name)
    if not player then
        return
    end

    local state = states[name]
    if not state then
        state = {
            hud_id = nil,
            job = nil,
            pulse = false,
            warned5 = false,
            warned1 = false,
        }
        states[name] = state
    end

    state.time_mode = time_mode == "game" and "game" or "real"
    state.remaining = math.max(0, math.floor(remaining))
    state.deadline_us = now_us(state) + state.remaining * 1000000
    state.pulse = false

    if state.remaining > 300 then
        state.warned5 = false
    end
    if state.remaining > 60 then
        state.warned1 = false
    end

    apply_hud(player, state, state.remaining)
    M.notify(name, state.remaining)

    if not state.job then
        local job = core.after(1, function()
            tick(name)
        end)
        job.is_ui_tick = true
        state.job = job
    end
end

function M.notify(name, remaining)
    local state = states[name]
    if not state then
        return
    end
    if remaining <= 300 and remaining > 60 and not state.warned5 then
        state.warned5 = true
        core.chat_send_player(name, "Timebox: 5 minutes left.")
    end
    if remaining <= 60 and not state.warned1 then
        state.warned1 = true
        core.chat_send_player(name, "Timebox: 1 minute left.")
    end
end

function M.clear(name)
    local state = states[name]
    if state and state.job then
        state.job:cancel()
    end
    states[name] = nil
end

return M
