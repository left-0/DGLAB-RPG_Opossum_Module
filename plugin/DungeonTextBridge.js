/*:
 * @target MZ
 * @plugindesc MV/MZ 文字、音频生命周期与游戏退出监听 v0.9.17
 * @author Dungeon Text Bridge
 * @param Port
 * @text 本机端口
 * @default 17321
 * @param Token
 * @text 连接口令
 * @default
 * @param GameRoot
 * @text 安装目录（PC 程序自动填写）
 * @default
 * @help
 * 支持标准 MV/MZ 对话窗口；在整句开始显示时发送一次。
 * 监听标准 WebAudio/Html5Audio 播放开始，上报 se/bgm/bgs/me 名称。
 * 单纯预加载不会上报；循环音频不会每次循环重复上报，静音播放也会上报。
 * 请使用 PC 程序的“安装到游戏”填写端口和口令。
 * 选项、图片文字、自定义窗口和绕过标准音频管理器的播放器需要单独适配。
 * 不重试失败请求，不影响游戏正常运行。
 */
(function () {
    'use strict';
    if (typeof PluginManager === 'undefined') return;
    var parameters = PluginManager.parameters('DungeonTextBridge');
    var port = Number(parameters.Port || 17321);
    var token = String(parameters.Token || '');
    if (!token || port < 1024 || port > 65535 || port % 1) {
        console.warn('[DungeonTextBridge] 请先在 PC 程序中安装插件并填写口令。');
        return;
    }
    var session = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2);
    var sequence = 0;
    var pending = 0;
    var outbox = [];
    var playbackSequence = 0;
    var activePlaybacks = Object.create(null);
    function gameRoot() {
        try {
            var path = require('path'), fs = require('fs'), candidates = [];
            // NW.js can expose app://./www/index.html, which is not a file path.
            if (typeof location !== 'undefined' && /^file:/i.test(location.href || '')) {
                var file = decodeURIComponent(location.pathname);
                if (/^\/[A-Za-z]:/.test(file)) file = file.slice(1);
                candidates.push(path.dirname(file));
            }
            if (typeof process !== 'undefined' && process.mainModule && process.mainModule.filename)
                candidates.push(path.dirname(process.mainModule.filename));
            if (parameters.GameRoot) candidates.push(String(parameters.GameRoot));
            for (var i = 0; i < candidates.length; i++) {
                var root = path.resolve(candidates[i]);
                if (path.basename(root).toLowerCase() === 'www') root = path.dirname(root);
                if (fs.existsSync(path.join(root, 'www', 'data', 'System.json')) || fs.existsSync(path.join(root, 'data', 'System.json'))) return root;
            }
        } catch (error) {}
        return '';
    }
    var installedRoot = gameRoot();
    function clean(text) {
        return String(text || '')
            .replace(/\x1bI\[(\d+)\]/gi, '<icon:$1>')
            .replace(/\x1b[A-Z]+(?:\[[^\]]*\])?/gi, '')
            .replace(/\x1b[{}.!|^><$]/g, '');
    }
    function send(event) {
        event.token = token;
        event.session = session;
        event.eventId = ++sequence;
        event.game = typeof $dataSystem !== 'undefined' && $dataSystem ? $dataSystem.gameTitle : '';
        event.engine = typeof Utils !== 'undefined' ? Utils.RPGMAKER_NAME : '';
        event.mapId = typeof $gameMap !== 'undefined' && $gameMap ? $gameMap.mapId() : 0;
        if (installedRoot) event.gameRoot = installedRoot;
        event.bridgeVersion = '0.9.17';
        event.sessionHeartbeat = true;
        if (typeof process !== 'undefined' && typeof process.pid === 'number') event.processId = process.pid;
        event._queuedAt = Date.now();
        // Serialize local requests so starts/stops stay ordered during rapid skips.
        if (outbox.length >= 1024) {
            var removable = -1;
            for (var q = 0; q < outbox.length; q++) if (outbox[q].audioAction !== 'stop') { removable = q; break; }
            if (removable < 0) removable = 0;
            outbox.splice(removable, 1);
        }
        outbox.push(event);
        flushEvents();
    }
    function flushEvents() {
        if (pending || !outbox.length) return;
        var event = outbox.shift();
        while (event.audioAction !== 'stop' && Date.now()-event._queuedAt > 1500) {
            if (!outbox.length) return;
            event = outbox.shift();
        }
        delete event._queuedAt;
        var xhr = new XMLHttpRequest();
        pending++;
        var finished = false;
        function done() { if (!finished) { finished = true; pending--; flushEvents(); } }
        xhr.onloadend = done;
        xhr.open('POST', 'http://127.0.0.1:' + port + '/event', true);
        xhr.timeout = 1000;
        xhr.setRequestHeader('Content-Type', 'text/plain;charset=UTF-8');
        try {
            xhr.send(JSON.stringify(event));
        } catch (error) { done(); console.warn('[DungeonTextBridge]', error); }
    }
    var publishedTextCount = 0;
    var capture = null;
    function addRun(runs, text, color) {
        text = String(text || '');
        if (!text || runs.length >= 4096) return;
        color = typeof color === 'string' && /^#[0-9a-f]{6}$/i.test(color) ? color.toLowerCase() : null;
        var last = runs[runs.length - 1];
        if (last && last.color === color) last.text = (last.text + text).slice(0, 16000);
        else runs.push({text: text.slice(0, 16000), color: color});
    }
    // These windows draw synchronously. Capture the colors actually used, including
    // custom default colors in LiveComment and DTextPicture's own Bitmap renderer.
    if (typeof Bitmap !== 'undefined' && typeof Bitmap.prototype.drawText === 'function') {
        var originalDraw = Bitmap.prototype.drawText;
        Bitmap.prototype.drawText = function (text) {
            var result = originalDraw.apply(this, arguments);
            if (capture) addRun(capture.runs, text, this.textColor);
            return result;
        };
    }
    function publishText(raw, kind, win, rendered, drawn) {
        raw = String(raw || '');
        if (win && win.hiddenWindow) win = win.hiddenWindow;
        var converted = raw;
        if (typeof rendered === 'string') {
            converted = rendered;
        } else if (win && typeof win.convertEscapeCharacters === 'function') {
            converted = win.convertEscapeCharacters(raw);
        } else {
            converted = raw.replace(/\\/g, '\x1b');
            for (var pass = 0; pass < 2; pass++) converted = converted.replace(/\x1bV\[(\d+)\]/gi, function (all, id) {
                return typeof $gameVariables !== 'undefined' ? String($gameVariables.value(Number(id))) : all;
            });
            converted = converted.replace(/\x1bN\[(\d+)\]/gi, function (all, id) {
                var actor = typeof $gameActors !== 'undefined' ? $gameActors.actor(Number(id)) : null;
                return actor ? actor.name() : all;
            });
        }
        var text = clean(converted);
        if (!text.trim()) return;
        function resolveColor(index) {
            try {
                if (win && typeof win.textColor === 'function') return win.textColor(index);
                if (typeof ColorManager !== 'undefined') return ColorManager.textColor(index);
                if (typeof ImageManager !== 'undefined') {
                    var skin = ImageManager.loadSystem('Window');
                    if (skin && skin.isReady()) return skin.getPixel(96 + index % 8 * 12 + 6, 144 + Math.floor(index / 8) * 12 + 6);
                }
            } catch (error) {}
            return null;
        }
        var runs = [], current = resolveColor(0), offset = 0, match;
        try { if (win && win.normalColor) current = win.normalColor(); } catch (error) {}
        var pattern = /(?:\x1b|\\)C\[(\d+)\]/gi;
        while ((match = pattern.exec(converted))) {
            addRun(runs, clean(converted.slice(offset, match.index)), current);
            current = resolveColor(Number(match[1]));
            offset = pattern.lastIndex;
        }
        addRun(runs, clean(converted.slice(offset)), current);
        if (drawn && drawn.length) runs = drawn;
        var firstColor = null;
        for (var r = 0; r < runs.length; r++) if (runs[r].color) { firstColor = runs[r].color; break; }
        send({source: 'dialogue', messageKind: kind, text: text.slice(0, 16000), raw: raw.slice(0, 16000), color: firstColor, colorRuns: runs});
        publishedTextCount++;
    }
    function observeText(target, method, kind, getText, onlyChanged, visibleText) {
        if (!target || typeof target[method] !== 'function') return;
        var original = target[method];
        target[method] = function () {
            var previous = this._text;
            var previousCount = publishedTextCount;
            var args = arguments;
            var parentCapture = capture;
            var drawing = {runs: []};
            capture = drawing;
            var result;
            try { result = original.apply(this, args); } finally { capture = parentCapture; }
            try {
                var raw = getText.call(this, args);
                var category = typeof kind === 'function' ? kind() : kind;
                if (category === 'battle' && publishedTextCount !== previousCount) return result;
                // A battle log refresh redraws older lines as well as the new line.
                var drawn = category === 'battle' && typeof this.addText === 'function' ? null : drawing.runs;
                if (!onlyChanged || previous !== raw) publishText(raw, category, this, visibleText && drawn && drawn.length ? drawn.map(function (run) { return run.text; }).join('') : undefined, drawn);
            } catch (error) { console.warn('[DungeonTextBridge]', error); }
            return result;
        };
    }
    if (typeof Window_BattleLog !== 'undefined') observeText(Window_BattleLog.prototype, 'addText', 'battle', function (args) { return args[0]; });
    if (typeof Window_Help !== 'undefined') observeText(Window_Help.prototype, 'setText', 'help', function (args) { return args[0]; }, true);
    if (typeof Window_ScrollText !== 'undefined') observeText(Window_ScrollText.prototype, 'startMessage', 'scroll', function () { return this._text; });
    var popupCategory = function () {
        return typeof $gameParty !== 'undefined' && $gameParty.inBattle && $gameParty.inBattle() ? 'battle' : 'popup';
    };
    if (typeof TickerManager !== 'undefined') observeText(TickerManager, 'show', popupCategory, function (args) { return args[0]; });
    if (typeof LCM !== 'undefined') observeText(LCM, 'show', 'popup', function (args) {
        if (typeof SceneManager !== 'undefined' && (!SceneManager._scene || !SceneManager._scene._liveCommentContainer)) return '';
        return args[0];
    });
    if (typeof Sprite_Picture !== 'undefined') observeText(Sprite_Picture.prototype, 'makeDynamicBitmap', 'popup', function () {
        var info = this.dTextInfo;
        if (!info || (this._dungeonPictureInfo === info && this._dungeonPictureText === info.value)) return '';
        this._dungeonPictureInfo = info;
        this._dungeonPictureText = info.value;
        return info.value;
    });
    if (typeof Torigoya !== 'undefined' && Torigoya.NotifyMessage && Torigoya.NotifyMessage.Window) {
        // Capture actual notification drawing, after visibility gating and translation.
        observeText(Torigoya.NotifyMessage.Window.prototype, 'drawItem', 'popup', function () {
            return this._notifyItem ? this._notifyItem.message : '';
        }, false, true);
    }
    if (typeof Sprite_Popup !== 'undefined') {
        var popupPrototype = Sprite_Popup.prototype;
        var originalPopup = popupPrototype.setMembers;
        if (typeof originalPopup === 'function') popupPrototype.setMembers = function () {
            var result = originalPopup.apply(this, arguments);
            try {
                var arg = this._arg || arguments[0];
                var win = typeof CommonPopupManager !== 'undefined' && CommonPopupManager.window ? CommonPopupManager.window() : null;
                if (arg && arg.text) publishText(arg.text, 'popup', win);
            } catch (error) { console.warn('[DungeonTextBridge]', error); }
            return result;
        };
    }
    if (typeof Window_Message !== 'undefined') {
        var originalMessage = Window_Message.prototype.startMessage;
        Window_Message.prototype.startMessage = function () {
            var result = originalMessage.apply(this, arguments);
            try {
                var raw = typeof $gameMessage !== 'undefined' ? $gameMessage.allText() : '';
                publishText(raw, 'dialogue', this, this._textState ? this._textState.text : undefined);
            } catch (error) { console.warn('[DungeonTextBridge]', error); }
            return result;
        };
    }
    function audioInfo(folder, name) {
        folder = String(folder || '').replace(/\\/g, '/').replace(/^audio\//i, '').replace(/^\/+|\/+$/g, '');
        var parts = folder.split('/'), first = parts[0].toLowerCase();
        var kind = /^(se|bgm|bgs|me|voice)$/.test(first) ? first : 'other';
        if (kind !== 'other') parts.shift();
        var full = parts.concat([String(name || '')]).join('/');
        if (!full || full.length > 512 || /(^|\/)\.\.?(\/|$)/.test(full) || /:/.test(full)) return null;
        return {kind: kind, name: full};
    }
    function observeBuffer(manager) {
        if (!manager || typeof manager.createBuffer !== 'function') return;
        var original = manager.createBuffer;
        manager.createBuffer = function (folder, name) {
            var buffer = original.apply(this, arguments);
            try { if (buffer && name) buffer._dungeonTextBridgeAudio = audioInfo(folder, name); }
            catch (error) { console.warn('[DungeonTextBridge]', error); }
            return buffer;
        };
    }
    function infoFromUrl(buffer) {
        var url = String(buffer._url || buffer.url || (buffer._audioElement && buffer._audioElement.src) || '');
        var match = /(?:^|\/)audio\/([^?#]+)/i.exec(url);
        if (!match) return null;
        var relative;
        try { relative = decodeURIComponent(match[1]); } catch (error) { return null; }
        relative = relative.replace(/\.(?:rpgmvo|rpgmvm|ogg_|m4a_|ogg|m4a|wav|mp3)$/i, '');
        var split = relative.lastIndexOf('/');
        if (split < 0) return {kind:'other', name:relative};
        return audioInfo(relative.slice(0,split),relative.slice(split+1));
    }
    if (typeof AudioManager !== 'undefined') observeBuffer(AudioManager);
    if (typeof AudioVoice !== 'undefined') observeBuffer(AudioVoice);
    function finishPlayback(buffer, playback, reason) {
        if (!playback || playback.ended) return;
        playback.ended = true;
        delete activePlaybacks[playback.id];
        if (playback.fadeTimer) clearTimeout(playback.fadeTimer);
        if (buffer._dungeonPlayback === playback) buffer._dungeonPlayback = null;
        send({source:'audio',audioAction:'stop',playbackId:playback.id,
            audioKind:playback.audio.kind,audioName:playback.audio.name,stopReason:reason});
    }
    function observeEnd(target, method) {
        if (!target || typeof target[method] !== 'function') return;
        var original = target[method];
        target[method] = function () {
            var playback = this._dungeonPlayback;
            var result = original.apply(this, arguments);
            if (!(method === '_onEnded' && this._audioElement && this._audioElement.loop)) {
                try { finishPlayback(this,playback,method); }
                catch (error) { console.warn('[DungeonTextBridge]',error); }
            }
            return result;
        };
    }
    function observeFade(target) {
        if (!target || typeof target.fadeOut !== 'function') return;
        var original = target.fadeOut;
        target.fadeOut = function (duration) {
            var result = original.apply(this,arguments);
            var buffer = this, playback = this._dungeonPlayback;
            if (playback && !playback.ended) {
                if (playback.fadeTimer) clearTimeout(playback.fadeTimer);
                var delay = Math.min(86400000,Math.max(0,Number(duration)||0)*1000);
                if (delay) playback.fadeTimer = setTimeout(function () { finishPlayback(buffer,playback,'fadeOut'); },delay);
                else finishPlayback(buffer,playback,'fadeOut');
            }
            return result;
        };
        if (typeof target.fadeIn === 'function') {
            var originalIn = target.fadeIn;
            target.fadeIn = function () {
                var result = originalIn.apply(this,arguments);
                var playback = this._dungeonPlayback;
                if (playback && playback.fadeTimer) {
                    clearTimeout(playback.fadeTimer);playback.fadeTimer = null;
                }
                return result;
            };
        }
    }
    function observeStart(target) {
        if (!target || typeof target._startPlaying !== 'function') return;
        var originalStart = target._startPlaying;
        target._startPlaying = function (loop, offset) {
            var previous = this._dungeonPlayback;
            var result = originalStart.apply(this, arguments);
            try {
                finishPlayback(this,previous,'replaced');
                var audio = this._dungeonTextBridgeAudio || infoFromUrl(this);
                if (audio) {
                    if (typeof Utils !== 'undefined' && Utils.RPGMAKER_NAME === 'MZ' && originalStart.length === 1) {
                        offset = loop;loop = this._loop;
                    }
                    // AudioStreaming and MZ use fields instead of start arguments.
                    loop = typeof loop === 'undefined' ? this._loop : loop;
                    offset = typeof offset === 'undefined' ? this._offset : offset;
                    var total = Number(this._totalTime || (this._buffer && this._buffer.duration) ||
                                (this._audioElement && this._audioElement.duration));
                    var pitch = Number(this._pitch || 1);
                    var duration = total > 0 && isFinite(total) && pitch > 0 ? Math.ceil(Math.max(0, total - (Number(offset) || 0)) / pitch * 1000) : null;
                    var playback = {id:'p'+(++playbackSequence),audio:audio};
                    this._dungeonPlayback = playback;
                    activePlaybacks[playback.id] = playback;
                    send({source:'audio',audioAction:'start',playbackId:playback.id,audioKind:audio.kind, audioName:audio.name,
                        loop:Boolean(loop), offset:Number(offset) || 0, pitch:pitch, durationMs:duration});
                }
            } catch (error) { console.warn('[DungeonTextBridge]', error); }
            return result;
        };
    }
    function observeLifecycle(target) {
        observeStart(target);
        ['stop','destroy','clear','_onEnded'].forEach(function (method) { observeEnd(target,method); });
        observeFade(target);
    }
    if (typeof WebAudio !== 'undefined') observeLifecycle(WebAudio.prototype);
    if (typeof Html5Audio !== 'undefined') observeLifecycle(Html5Audio);

    // Quiet looping audio still proves the game/session is alive. A complete
    // snapshot also repairs a missed per-buffer stop without replaying sounds.
    if (typeof setInterval === 'function') setInterval(function () {
        send({source:'lifecycle',action:'heartbeat',activePlaybackIds:Object.keys(activePlaybacks)});
    },1000);
    var sessionClosed = false;
    function closeSession() {
        if (sessionClosed) return;
        sessionClosed = true;
        send({source:'lifecycle',action:'closed'});
    }
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('pagehide',closeSession);
        window.addEventListener('beforeunload',closeSession);
    }

    // The desktop sends only skill modes and one explicitly selected inventory operation.
    if (!installedRoot || typeof Game_Action === 'undefined' || typeof Game_Party === 'undefined' ||
            typeof SceneManager === 'undefined' || typeof setInterval !== 'function') return;
    var skillModes = Object.create(null), readyParty = null, partyRevision = 0;
    var rpgBusy = false, needCatalogue = false, ack = null;

    function currentParty() {
        var party = typeof $gameParty !== 'undefined' ? $gameParty : null;
        if (party !== readyParty) {
            readyParty = party;
            partyRevision++;
        }
        var scene = SceneManager._scene;
        var active = (typeof Scene_Map !== 'undefined' && scene instanceof Scene_Map) ||
                     (typeof Scene_Battle !== 'undefined' && scene instanceof Scene_Battle);
        return party && active ? String(partyRevision) : '';
    }

    function entries(table) {
        var result = [];
        for (var i = 1; i < table.length && result.length < 10000; i++) {
            var row = table[i];
            if (row && row.id === i && row.name) result.push([i, String(row.name).slice(0, 120)]);
        }
        return result;
    }

    var maxItems = Game_Party.prototype.maxItems;
    Game_Party.prototype.maxItems = function (item) {
        if (item && typeof $dataItems !== 'undefined' && $dataItems && $dataItems[item.id] === item &&
                this._dglab999Items && this._dglab999Items[item.id]) return 999;
        return maxItems.apply(this, arguments);
    };

    function applyItem(command) {
        var result = {id: command.id, count: null};
        if (!command.party || currentParty() !== command.party || typeof command.itemId !== 'number' ||
                command.itemId % 1 || command.itemId < 1) return result;
        var item = $dataItems[command.itemId], party = readyParty;
        if (!item) return result;
        try {
            if (!party._dglab999Items) party._dglab999Items = {};
            party._dglab999Items[item.id] = true;
            party.gainItem(item, 999 - party.numItems(item), false);
            result.count = party.numItems(item);
        } catch (error) { console.warn('[DungeonTextBridge] 物品设置失败', error); }
        return result;
    }

    setInterval(function () {
        if (rpgBusy || typeof $dataSkills === 'undefined' || !$dataSkills ||
                typeof $dataItems === 'undefined' || !$dataItems) return;
        var request = {token: token, gameRoot: installedRoot, session: session, party: currentParty(), ack: ack};
        if (needCatalogue) request.catalogue = {skills: entries($dataSkills), items: entries($dataItems)};
        var xhr = new XMLHttpRequest();
        xhr.open('POST', 'http://127.0.0.1:' + port + '/rpg', true);
        xhr.timeout = 1500;
        xhr.setRequestHeader('Content-Type', 'text/plain;charset=UTF-8');
        xhr.onloadend = function () {
            rpgBusy = false;
            if (xhr.status !== 200) return;
            try {
                var reply = JSON.parse(xhr.responseText);
                if (!reply.active) {
                    needCatalogue = false;
                    return;
                }
                needCatalogue = Boolean(reply.needCatalogue);
                skillModes = reply.skills || Object.create(null);
                if (reply.item && (!ack || ack.id !== reply.item.id)) ack = applyItem(reply.item);
                if (!reply.item) ack = null;
            } catch (error) { console.warn('[DungeonTextBridge] 游戏工具同步失败', error); }
        };
        try {
            rpgBusy = true;
            xhr.send(JSON.stringify(request));
        } catch (error) { rpgBusy = false; }
    }, 1000);

    function skillMode(action) {
        if (typeof $gameParty === 'undefined' || !$gameParty || !$gameParty.inBattle() || !action.isSkill()) return '';
        var item = action.item(), mode = item && skillModes[item.id];
        return mode === 'kill' || mode === 'suicide' ? mode : '';
    }

    var makeTargets = Game_Action.prototype.makeTargets;
    Game_Action.prototype.makeTargets = function () {
        var mode = skillMode(this);
        if (!mode) return makeTargets.apply(this, arguments);
        var subject = this.subject();
        if (mode === 'suicide') return [subject];
        var enemies = subject.opponentsUnit().aliveMembers();
        var original = makeTargets.apply(this, arguments).filter(function (entry) {
            return enemies.indexOf(entry) >= 0;
        });
        return original.length ? original : enemies.slice(0, 1);
    };

    var applyAction = Game_Action.prototype.apply;
    Game_Action.prototype.apply = function (target) {
        var mode = skillMode(this);
        if (!mode) return applyAction.apply(this, arguments);
        var subject = this.subject();
        if (mode === 'suicide') target = subject;
        if (!target || (mode === 'kill' && subject.opponentsUnit().aliveMembers().indexOf(target) < 0)) return;
        if (subject !== target) subject.clearResult();
        target.clearResult();
        var result = target.result();
        result.used = true;
        result.success = true;
        result.hpAffected = true;
        result.hpDamage = target.hp;
        target.setHp(0);
    };

    ['itemCnt', 'itemMrf', 'isCertainHit'].forEach(function (key) {
        var original = Game_Action.prototype[key];
        if (typeof original !== 'function') return;
        Game_Action.prototype[key] = function () {
            return skillMode(this) ? (key === 'isCertainHit' ? true : 0) : original.apply(this, arguments);
        };
    });
})();
