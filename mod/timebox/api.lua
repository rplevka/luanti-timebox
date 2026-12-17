local M = {}

function M.new(core, http, base_url, token, device_id)
    local self = {}

    local function request(method, path, payload, callback)
        local req = {
            url = base_url .. path,
            method = method,
            extra_headers = {
                "Authorization: Bearer " .. token,
                "Content-Type: application/json",
            },
            timeout = 5,
        }
        if payload ~= nil then
            if device_id ~= nil and device_id ~= "" then
                payload.device_id = device_id
            end
            req.data = core.write_json(payload)
        end
        http.fetch(req, function(res)
            if not res or not res.succeeded then
                callback(nil, (res and res.timeout) and "timeout" or "network")
                return
            end
            local data = nil
            if res.data and res.data ~= "" then
                local parsed, parse_error = core.parse_json(res.data, nil, true)
                if parse_error then
                    callback(nil, "invalid_response")
                    return
                end
                data = parsed
            end
            local result = type(data) == "table" and data or nil
            if res.code >= 200 and res.code < 300 then
                if data ~= nil and result == nil then
                    callback(nil, "invalid_response")
                    return
                end
                callback(result or {}, nil)
            else
                local code = (result and result.error)
                    or ("http_" .. tostring(res.code))
                callback(result, code)
            end
        end)
    end

    function self.start(luanti_name, client_id, world_name, callback)
        request("POST", "/v1/play/sessions", {
            luanti_name = luanti_name,
            client_id = client_id,
            world_name = world_name,
        }, callback)
    end

    function self.heartbeat(session_id, luanti_name, reported_elapsed_seconds, callback)
        local payload = {luanti_name = luanti_name}
        if reported_elapsed_seconds ~= nil then
            payload.reported_elapsed_seconds = reported_elapsed_seconds
        end
        request("POST", "/v1/play/sessions/" .. session_id .. "/heartbeat", payload, callback)
    end

    function self.finish(session_id, luanti_name, reported_elapsed_seconds, callback)
        local payload = {luanti_name = luanti_name}
        if reported_elapsed_seconds ~= nil then
            payload.reported_elapsed_seconds = reported_elapsed_seconds
        end
        request("POST", "/v1/play/sessions/" .. session_id .. "/end", payload, callback)
    end

    return self
end

return M
