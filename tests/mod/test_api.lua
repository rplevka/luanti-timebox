local Api = dofile("mod/timebox/api.lua")

local core = {
    write_json = function(data) return data end,
    parse_json = function(data) return data end,
}

local http = {requests = {}}
function http.fetch(request, callback)
    table.insert(http.requests, request)
    callback({
        succeeded = true,
        code = 201,
        data = {session_id = "s1", remaining_seconds = 600},
    })
end

local api = Api.new(core, http, "http://nas:8088", "tok", "kuba-pc")
local started = false
api.start("kid1", "c1", "w1", function(result, err)
    started = true
    assert(err == nil)
    assert(result.session_id == "s1")
end)
assert(started)
assert(http.requests[1].method == "POST")
assert(http.requests[1].url == "http://nas:8088/v1/play/sessions")
local headers = http.requests[1].extra_headers
assert(type(headers) == "table" and #headers == 2)
assert(headers[1] == "Authorization: Bearer tok")
assert(headers[2] == "Content-Type: application/json")
assert(http.requests[1].headers == nil, "Luanti ignores a map named headers")
assert(http.requests[1].data.luanti_name == "kid1")
assert(http.requests[1].data.client_id == "c1")
assert(http.requests[1].data.device_id == "kuba-pc")
assert(http.requests[1].timeout == 5)

-- Heartbeat requests carry the mod-side elapsed time so the service can use
-- it when the game clock mode is enabled.
http.requests = {}
api.heartbeat("s1", "kid1", 17, function(result, err)
    assert(err == nil)
    assert(result.remaining_seconds == 600)
end)
assert(http.requests[1].url == "http://nas:8088/v1/play/sessions/s1/heartbeat")
assert(http.requests[1].data.luanti_name == "kid1")
assert(http.requests[1].data.device_id == "kuba-pc")
assert(http.requests[1].data.reported_elapsed_seconds == 17)

http.requests = {}
api.finish("s1", "kid1", 42, function(result, err)
    assert(err == nil)
end)
assert(http.requests[1].url == "http://nas:8088/v1/play/sessions/s1/end")
assert(http.requests[1].data.reported_elapsed_seconds == 42)
assert(http.requests[1].data.device_id == "kuba-pc")

local closed_http = {
    fetch = function(request, callback)
        callback({
            succeeded = true,
            code = 410,
            data = {error = "session_closed", close_reason = "stale"},
        })
    end,
}
local closed_api = Api.new(core, closed_http, "http://nas:8088", "tok")
closed_api.heartbeat("s1", "kid1", nil, function(result, err)
    assert(err == "session_closed")
    assert(result.close_reason == "stale")
end)

local timeout_http = {
    fetch = function(request, callback)
        callback({succeeded = false, timeout = true})
    end,
}
local timeout_api = Api.new(core, timeout_http, "http://nas:8088", "tok")
timeout_api.heartbeat("s1", "kid1", nil, function(result, err)
    assert(result == nil)
    assert(err == "timeout")
end)

local scalar_error_http = {
    fetch = function(request, callback)
        callback({succeeded = true, code = 403, data = 403})
    end,
}
local scalar_error_api = Api.new(core, scalar_error_http, "http://nas:8088", "tok")
local scalar_result = "unset"
local scalar_err = "unset"
scalar_error_api.start("kid1", "c1", "w1", function(result, err)
    scalar_result = result
    scalar_err = err
end)
assert(scalar_result == nil)
assert(scalar_err == "http_403")

local scalar_success_http = {
    fetch = function(request, callback)
        callback({succeeded = true, code = 200, data = 42})
    end,
}
local scalar_success_api = Api.new(core, scalar_success_http, "http://nas:8088", "tok")
scalar_success_api.heartbeat("s1", "kid1", nil, function(result, err)
    assert(result == nil)
    assert(err == "invalid_response")
end)
