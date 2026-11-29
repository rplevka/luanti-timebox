local M = {}

local function sanitize(name)
    return (name:gsub("[^%w_-]", "_"))
end

function M.new(core, dir)
    local self = {}
    local sep = DIR_DELIM or "/"

    core.mkdir(dir)

    local function client_path()
        return dir .. sep .. "client_id"
    end

    local function pending_path(name)
        return dir .. sep .. "pending-" .. sanitize(name) .. ".dat"
    end

    function self.get_client_id()
        local file = io.open(client_path(), "rb")
        if file then
            local value = file:read("*a")
            file:close()
            if value and #value > 0 then
                return value
            end
        end
        local value = core.sha256(
            tostring(core.get_us_time()) .. tostring(os.time()) .. tostring(math.random())
        )
        core.safe_file_write(client_path(), value)
        return value
    end

    function self.read_pending(name)
        local file = io.open(pending_path(name), "rb")
        if not file then
            return nil
        end
        local data = file:read("*a")
        file:close()
        if not data or data == "" then
            return nil
        end
        local ok, value = pcall(core.deserialize, data)
        if not ok or type(value) ~= "table" then
            return nil
        end
        return value
    end

    function self.write_pending(name, data)
        core.safe_file_write(pending_path(name), core.serialize(data))
    end

    function self.clear_pending(name)
        os.remove(pending_path(name))
    end

    return self
end

return M
