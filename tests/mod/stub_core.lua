DIR_DELIM = "/"

local M = {}

function M.new()
    local core = {}
    core.dir = "/tmp/timebox-test-core"
    core.mkdir = function(path)
        os.execute("mkdir -p '" .. path .. "'")
    end
    core.get_mod_data_path = function()
        return core.dir
    end
    core.sha256 = function(value)
        return string.rep("ab", 32)
    end
    core.safe_file_write = function(path, content)
        local file = assert(io.open(path, "wb"))
        file:write(content)
        file:close()
        return true
    end
    core.serialize = function(data)
        local parts = {}
        for key, value in pairs(data) do
            local encoded_key = "[" .. string.format("%q", key) .. "]"
            if type(value) == "string" then
                table.insert(parts, encoded_key .. "=" .. string.format("%q", value))
            else
                table.insert(parts, encoded_key .. "=" .. tostring(value))
            end
        end
        return "return {" .. table.concat(parts, ",") .. "}"
    end
    core.deserialize = function(text)
        local chunk = assert(load(text))
        return chunk()
    end
    core.get_us_time = function()
        return 123456789
    end
    core.write_json = function(data)
        return data
    end
    core.parse_json = function(data)
        return data
    end
    return core
end

return M
