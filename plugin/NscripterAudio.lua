-- DGLAB-RPG Lilitales audio observer. The original engine still plays the audio.
do
    local logpath = ".dglab-nscripter/audio.tsv"
    local log = io.open(logpath, "wb")
    if log then
        log:write("DGLABNS\t", tostring(os.time()), "-", tostring({}):gsub("[^%w]", ""), "\n")
        log:close()
    end

    local function emit(action, channel, loop, name)
        local log = io.open(logpath, "ab")
        if not log then return end
        log:write(action, "\t", tostring(channel), "\t", loop and "1" or "0", "\t", name or "", "\n")
        log:close()
    end

    local function music(command, loop)
        local name = NSPopStr()
        NSExec(command .. ' "' .. name .. '"')
        emit("start", "bgm", loop, name)
    end

    local function wave(command, loop)
        local channel = NSPopInt()
        NSPopComma()
        local name = NSPopStr()
        NSExec(command .. " " .. channel .. ',"' .. name .. '"')
        emit("start", channel, loop, name)
    end

    -- glbm, glbmstop and glstp replace only the instructions inside the
    -- game's own subroutines. Their wrappers and save offsets are preserved.
    function NSCOM_glbm() music("_bgm", true) end
    function NSCOM_bgmonce() music("_bgmonce", false) end
    function NSCOM_dwave() wave("_dwave", false) end
    function NSCOM_dwaveloop() wave("_dwaveloop", true) end
    function NSCOM_glbmstop()
        NSExec("_bgmstop")
        emit("stop", "bgm")
    end
    function NSCOM_glstp()
        NSExec("_stop")
        emit("stop", "bgm")
    end
    function NSCOM_dwavestop()
        local channel = NSPopInt()
        NSExec("_dwavestop " .. channel)
        emit("stop", channel)
    end
    function NSCOM_end()
        emit("quit", "*")
        NSExec("_end")
    end
    for _, command in ipairs({"glbm", "bgmonce", "dwave", "dwaveloop", "glbmstop", "glstp", "dwavestop", "end"}) do
        NSExec("luasub " .. command)
    end
end
