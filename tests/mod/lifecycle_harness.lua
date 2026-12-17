local M = {}

function M.new()
    local core = dofile("tests/mod/stub_core.lua").new()
    local harness = {
        core = core,
        http = {queue = {}, requests = {}, pending = {}, manual = false},
        settings = {
            ["timebox.service_url"] = "http://nas:8088",
            ["timebox.token"] = "tok",
            ["timebox.heartbeat_seconds"] = "30",
        },
        players = {},
        kicks = {},
        logs = {},
        chats = {},
        jobs = {},
        now_us = 1000,
        wall_now = 1000000,
        data_dir = "/tmp/timebox-lifecycle",
    }

    local original_os_time = os.time
    os.time = function(t)
        if t == nil then
            return harness.wall_now
        end
        return original_os_time(t)
    end

    core.request_http_api = function()
        return harness.http
    end
    core.settings = {
        get = function(_, name)
            return harness.settings[name]
        end,
    }
    core.get_current_modname = function()
        return "timebox"
    end
    core.get_modpath = function()
        return "mod/timebox"
    end
    core.get_mod_data_path = function()
        return harness.data_dir
    end
    core.get_worldpath = function()
        return "/tmp/timebox-world"
    end
    core.get_us_time = function()
        harness.now_us = harness.now_us + 1
        return harness.now_us
    end
    core.log = function(level, message)
        table.insert(harness.logs, {level = level, message = message})
    end
    core.chat_send_player = function(name, message)
        table.insert(harness.chats, {name = name, message = message})
    end
    core.kick_player = function(name, message)
        table.insert(harness.kicks, {name = name, message = message})
        harness.players[name] = nil
    end
    core.get_player_by_name = function(name)
        return harness.players[name]
    end
    core.after = function(delay, fn)
        local job = {delay = delay, fn = fn, cancelled = false}
        function job:cancel()
            self.cancelled = true
        end
        table.insert(harness.jobs, job)
        return job
    end
    core.register_on_joinplayer = function(callback)
        harness.on_join = callback
    end
    core.register_on_leaveplayer = function(callback)
        harness.on_leave = callback
    end
    core.register_on_shutdown = function(callback)
        harness.on_shutdown = callback
    end

    harness.http.fetch = function(request, callback)
        table.insert(harness.http.requests, request)
        if harness.http.manual then
            table.insert(harness.http.pending, {request = request, callback = callback})
        else
            local response = table.remove(harness.http.queue, 1)
            assert(response, "no queued response for " .. request.url)
            callback(response)
        end
    end

    function harness.http.respond(response)
        local pending = table.remove(harness.http.pending, 1)
        assert(pending, "no pending request")
        pending.callback(response)
    end

    function harness.player(name)
        local player = {name = name, huds = {}}
        function player:get_player_name()
            return self.name
        end
        function player:hud_add(definition)
            table.insert(self.huds, definition)
            return #self.huds
        end
        function player:hud_change(id, key, value)
            self.huds[id][key] = value
        end
        return player
    end

    function harness.join(name)
        local player = harness.player(name)
        harness.players[name] = player
        assert(harness.on_join, "join callback not registered")
        harness.on_join(player)
    end

    function harness.leave(name)
        local player = harness.players[name]
        if not player then
            return
        end
        assert(harness.on_leave, "leave callback not registered")
        harness.on_leave(player)
        harness.players[name] = nil
    end

    function harness.run_next()
        while #harness.jobs > 0 do
            local job = table.remove(harness.jobs, 1)
            if not job.cancelled then
                if job.is_ui_tick then
                    job:cancel()
                else
                    harness.now_us = harness.now_us + math.floor(job.delay * 1000000)
                    harness.wall_now = harness.wall_now + math.floor(job.delay)
                    job.fn()
                    return job
                end
            end
        end
        return nil
    end

    function harness.next_delay()
        for _, job in ipairs(harness.jobs) do
            if not job.cancelled and not job.is_ui_tick then
                return job.delay
            end
        end
        return nil
    end

    function harness.load()
        _G.core = core
        _G.DIR_DELIM = "/"
        dofile("mod/timebox/init.lua")
        return harness
    end

    return harness
end

return M
