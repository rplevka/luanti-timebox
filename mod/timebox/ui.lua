local M = {}

local huds = {}
local warned = {}

function M.update_hud(name, remaining)
    local player = core.get_player_by_name(name)
    if not player then
        return
    end
    local seconds = math.max(0, math.floor(remaining))
    local text = string.format(
        "Time left: %d:%02d", math.floor(seconds / 60), seconds % 60
    )
    if huds[name] then
        player:hud_change(huds[name], "text", text)
    else
        huds[name] = player:hud_add({
            hud_elem_type = "text",
            position = {x = 0.5, y = 0},
            offset = {x = 0, y = 8},
            text = text,
            alignment = {x = 0, y = 0},
            number = 0xFFFFFF,
            scale = {x = 1, y = 1},
        })
    end

    if seconds <= 300 and seconds > 60 and not warned[name .. ":5"] then
        warned[name .. ":5"] = true
        core.chat_send_player(name, "Timebox: 5 minutes left.")
    end
    if seconds <= 60 and not warned[name .. ":1"] then
        warned[name .. ":1"] = true
        core.chat_send_player(name, "Timebox: 1 minute left.")
    end
end

function M.clear(name)
    huds[name] = nil
    warned[name .. ":5"] = nil
    warned[name .. ":1"] = nil
end

return M
