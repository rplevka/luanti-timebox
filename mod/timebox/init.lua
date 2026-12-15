local modname = core.get_current_modname()
local http = core.request_http_api()
if not http then
    core.log(
        "error",
        "[timebox] HTTP API unavailable. Add 'timebox' to secure.http_mods."
    )
    return
end

local function setting(name, default)
    local value = core.settings:get(name)
    if value == nil or value == "" then
        return default
    end
    return value
end

local service_url = setting("timebox.service_url", "")
local token = setting("timebox.token", "")
local heartbeat_seconds = tonumber(setting("timebox.heartbeat_seconds", "30")) or 30
heartbeat_seconds = math.max(1, heartbeat_seconds)

if service_url == "" or token == "" then
    core.log(
        "error",
        "[timebox] timebox.service_url and timebox.token are required."
    )
    return
end

local modpath = core.get_modpath(modname)
local State = dofile(modpath .. DIR_DELIM .. "state.lua")
local Api = dofile(modpath .. DIR_DELIM .. "api.lua")
local UI = dofile(modpath .. DIR_DELIM .. "ui.lua")

local state = State.new(
    core, core.get_mod_data_path() .. DIR_DELIM .. "timebox"
)
local client_id = state.get_client_id()
local device_id = setting("timebox.device_id", "")
if device_id == "" then
    device_id = client_id
end
core.log("action", "[timebox] device id: " .. device_id)
local api = Api.new(core, http, service_url, token, device_id)
local world_name = core.get_worldpath():match("([^/\\]+)$") or "world"
local players = {}

local begin
local schedule
local heartbeat
local recover_stale

local function now_us()
    return core.get_us_time()
end

local function elapsed_seconds(session)
    return math.max(
        0, math.floor((now_us() - session.started_us) / 1000000)
    )
end

local function pending_data(name, session)
    return {
        session_id = session.session_id,
        luanti_name = name,
        reported_elapsed_seconds = elapsed_seconds(session),
    }
end

local function persist(name, session)
    state.write_pending(name, pending_data(name, session))
end

local function remaining_seconds(session)
    return math.max(
        0, math.ceil((session.deadline_us - now_us()) / 1000000)
    )
end

local function online(name)
    return core.get_player_by_name(name) ~= nil
end

local function kick(name, message)
    local player = core.get_player_by_name(name)
    if player then
        core.kick_player(name, message)
    else
        players[name] = nil
        UI.clear(name)
    end
end

local function end_session(name, session)
    local data = pending_data(name, session)
    state.write_pending(name, data)
    api.finish(
        session.session_id,
        name,
        data.reported_elapsed_seconds,
        function(result, err)
            if err == nil or err == "not_found" then
                state.clear_pending(name)
            end
        end
    )
end

function recover_stale(name, session)
    state.write_pending(name, pending_data(name, session))
    api.finish(
        session.session_id,
        name,
        elapsed_seconds(session),
        function(result, err)
            if err ~= nil and err ~= "not_found" then
                local remaining = remaining_seconds(session)
                if remaining <= 0 then
                    players[name] = nil
                    UI.clear(name)
                    kick(name, "Time's up. Ask a parent to add minutes.")
                    return
                end
                session.heartbeat_job = core.after(
                    math.min(heartbeat_seconds, remaining),
                    function()
                        recover_stale(name, session)
                    end
                )
                return
            end

            state.clear_pending(name)
            players[name] = nil
            UI.clear(name)
            begin(name, session)
        end
    )
end

function heartbeat(name)
    local session = players[name]
    if not session then
        return
    end
    session.heartbeat_job = nil
    persist(name, session)
    api.heartbeat(session.session_id, name, function(result, err)
        local current = players[name]
        if not current or current.session_id ~= session.session_id then
            return
        end

        if err == nil then
            current.remaining = result.remaining_seconds
            current.deadline_us = now_us() + result.remaining_seconds * 1000000
            persist(name, current)
            UI.update_hud(name, result.remaining_seconds)
            if result.stop then
                kick(name, "Time's up. Ask a parent to add minutes.")
                return
            end
            schedule(name)
            return
        end

        if err == "session_closed" then
            local reason = result and result.close_reason
            if reason == "stale" then
                recover_stale(name, current)
            else
                players[name] = nil
                UI.clear(name)
                state.clear_pending(name)
                kick(
                    name,
                    reason == "replaced"
                        and "You started playing in another world or device."
                        or "Your timebox session was closed."
                )
            end
            return
        end

        if err == "not_found" then
            players[name] = nil
            UI.clear(name)
            state.clear_pending(name)
            kick(name, "Your timebox session is missing. Ask a parent.")
            return
        end

        if err == "unknown_player" then
            players[name] = nil
            UI.clear(name)
            state.clear_pending(name)
            kick(name, "Ask a parent to set up your Luanti account.")
            return
        end

        if err == "inactive_player" then
            kick(name, "Ask a parent to check your timebox account.")
            return
        end

        if err == "invalid_token" then
            core.log("error", "[timebox] invalid MOD_TOKEN")
            kick(name, "Timebox is not configured. Ask a parent.")
            return
        end

        local remaining = remaining_seconds(current)
        if remaining <= 0 then
            kick(name, "Time's up. Ask a parent to add minutes.")
            return
        end
        current.heartbeat_job = core.after(
            math.min(heartbeat_seconds, remaining),
            function()
                heartbeat(name)
            end
        )
    end)
end

function schedule(name)
    local session = players[name]
    if not session then
        return
    end
    if session.heartbeat_job then
        session.heartbeat_job:cancel()
        session.heartbeat_job = nil
    end
    local remaining = remaining_seconds(session)
    if remaining <= 0 then
        heartbeat(name)
        return
    end
    session.heartbeat_job = core.after(
        math.min(heartbeat_seconds, remaining),
        function()
            heartbeat(name)
        end
    )
end

local function on_started(name, result)
    local session = {
        session_id = result.session_id,
        started_us = now_us(),
        deadline_us = now_us() + result.remaining_seconds * 1000000,
        remaining = result.remaining_seconds,
        heartbeat_job = nil,
    }

    if not online(name) then
        end_session(name, session)
        return
    end

    players[name] = session
    persist(name, session)
    UI.update_hud(name, result.remaining_seconds)
    schedule(name)
end

function begin(name, fallback)
    if not online(name) then
        return
    end
    api.start(name, client_id, world_name, function(result, err)
        if err == nil then
            on_started(name, result)
            return
        end

        if err == "no_time" then
            kick(name, "No time left. Ask a parent to add minutes.")
        elseif err == "already_playing" then
            kick(
                name,
                "Luanti is already being played in another world or device."
            )
        elseif err == "unknown_player" or err == "inactive_player" then
            kick(name, "Ask a parent to set up your Luanti account.")
        elseif err == "invalid_token" then
            core.log("error", "[timebox] invalid MOD_TOKEN")
            kick(name, "Timebox is not configured. Ask a parent.")
        elseif
            fallback
            and (
                err == "network"
                or err == "timeout"
                or (type(err) == "string" and err:match("^http_5"))
            )
        then
            local remaining = remaining_seconds(fallback)
            if remaining <= 0 then
                players[name] = nil
                UI.clear(name)
                kick(name, "Time's up. Ask a parent to add minutes.")
                return
            end
            players[name] = fallback
            UI.update_hud(name, remaining)
            fallback.heartbeat_job = core.after(
                math.min(heartbeat_seconds, remaining),
                function()
                    begin(name, fallback)
                end
            )
        else
            kick(name, "The time server is unavailable. Try again later.")
        end
    end)
end

local function settle_pending(name, done)
    local pending = state.read_pending(name)
    if not pending or not pending.session_id then
        done()
        return
    end
    api.finish(
        pending.session_id,
        name,
        pending.reported_elapsed_seconds,
        function(result, err)
            if err == nil or err == "not_found" then
                state.clear_pending(name)
            end
            done()
        end
    )
end

core.register_on_joinplayer(function(player)
    local name = player:get_player_name()
    settle_pending(name, function()
        begin(name)
    end)
end)

core.register_on_leaveplayer(function(player)
    local name = player:get_player_name()
    local session = players[name]
    UI.clear(name)
    if not session then
        return
    end
    if session.heartbeat_job then
        session.heartbeat_job:cancel()
        session.heartbeat_job = nil
    end
    players[name] = nil
    end_session(name, session)
end)

core.register_on_shutdown(function()
    for name, session in pairs(players) do
        if session.heartbeat_job then
            session.heartbeat_job:cancel()
        end
        end_session(name, session)
    end
    players = {}
end)
