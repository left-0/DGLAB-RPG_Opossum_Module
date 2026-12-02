/* Loaded before the game's frontend. Only observations go to the Electron main process. */
(function observe(generic) {
    'use strict';
    const publish = console.debug.bind(console);
    const prefix = '[DGLAB-HENTEN-AUDIO]';
    const buffers = new WeakMap(), media = new WeakMap(), sources = new WeakMap();
    const checks = new Set();
    let timer;
    let sequence = 0;
    function watch(check) {
        checks.add(check);
        if (timer === undefined) timer = setInterval(() => { for (const fn of checks) fn(); }, 40);
        return () => {
            checks.delete(check);
            if (!checks.size) { clearInterval(timer); timer = undefined; }
        };
    }
    function identify(src) {
        try {
            const url = new URL(src, location.href);
            if (url.protocol !== 'file:') return null;
            if (generic) {
                const parts = decodeURIComponent(url.pathname).split('/');
                const file = parts.pop();
                const match = /^(.*)\.(wav|mp3|ogg|opus|flac|m4a|aac|webm)$/i.exec(file);
                if (!match || !match[1] || match[1].length > 512 || /[:\\\x00-\x1f]/.test(match[1])) return null;
                const groups = {se:'se',sfx:'se',effects:'se',fx:'se',voice:'voice',voices:'voice',dialogue:'voice',
                    bgm:'bgm',music:'bgm',bgs:'bgs',ambience:'bgs',me:'me'};
                const labelled = parts.map(p => groups[p.toLowerCase()]).filter(k => typeof k === 'string').pop();
                const named = /^(voice|dialogue|bgm|music|bgs|sfx|se)[\d_ -]/i.exec(match[1]);
                return {audioKind:labelled || (named && groups[named[1].toLowerCase()]) || 'other', audioName:match[1]};
            }
            const match = decodeURIComponent(url.pathname).match(/\/audio\/(se|bgm)\/(.+)\.mp3$/i);
            if (!match || match[2].length > 512 || match[2].split('/').some(x => !x || x === '.' || x === '..' || /[:\\]/.test(x))) return null;
            return {audioKind: match[1].toLowerCase(), audioName: match[2]};
        } catch { return null; }
    }
    Object.defineProperty(globalThis, '__dglabMarkHentenBgm', {value(buffer, src) {
        const asset = identify(src);
        if (buffer && asset?.audioKind === 'bgm') buffers.set(buffer, asset);
    }});
    if (generic) {
        const downloaded = new WeakMap();
        if (globalThis.Response) {
            const original = Response.prototype.arrayBuffer;
            Response.prototype.arrayBuffer = function (...args) {
                const asset = identify(this.url);
                const result = original.apply(this, args);
                return asset ? result.then(value => { downloaded.set(value, asset); return value; }) : result;
            };
        }
        if (globalThis.XMLHttpRequest) {
            const prototype = XMLHttpRequest.prototype;
            const response = Object.getOwnPropertyDescriptor(prototype, 'response');
            if (response?.configurable && response.get) Object.defineProperty(prototype, 'response', {...response, get() {
                const result = response.get.call(this);
                const asset = result instanceof ArrayBuffer && identify(this.responseURL);
                if (asset) downloaded.set(result, asset);
                return result;
            }});
        }
        const prototype = globalThis.BaseAudioContext?.prototype;
        const decode = prototype?.decodeAudioData;
        if (decode) prototype.decodeAudioData = function (data, callback, ...rest) {
            const asset = downloaded.get(data);
            if (!asset) return decode.apply(this, arguments);
            const remember = buffer => { buffers.set(buffer, asset); return buffer; };
            const done = typeof callback === 'function' ? buffer => callback(remember(buffer)) : callback;
            const result = decode.call(this, data, done, ...rest);
            return result?.then ? result.then(remember) : result;
        };
    }
    function report(playback, loopIndex, seconds, loop) {
        const ms = seconds * 1000;
        publish(prefix+JSON.stringify({...playback, audioAction: loopIndex ? 'cycle' : 'start', loopIndex, loop: !!loop,
            durationMs: Number.isFinite(ms) && ms > 0 ? Math.ceil(ms) : null}));
    }
    function begin(asset, seconds, loop) {
        const playback = {...asset, playbackId: 'p'+(++sequence)};
        report(playback, 0, seconds, loop);
        return playback;
    }
    function end(playback) {
        if (playback) publish(prefix+JSON.stringify({...playback, audioAction:'stop'}));
    }
    if (globalThis.HTMLMediaElement) {
        const prototype = HTMLMediaElement.prototype, play = prototype.play;
        function observeMedia(element) {
            if (!media.has(element)) {
                const state = {playback:null, previous:0, loopIndex:0, unwatch:null};
                media.set(element, state);
                const check = () => {
                    if (!state.playback || !element.loop || element.paused || element.ended) return;
                    const current = element.currentTime;
                    const prior = state.previous;
                    state.previous = current;
                    if (current < prior - 0.01) report(state.playback, ++state.loopIndex,
                        (element.duration-current)/element.playbackRate, true);
                };
                const finish = () => {
                    const playback=state.playback;
                    state.playback=null;
                    state.unwatch?.();state.unwatch=null;
                    end(playback);
                };
                element.addEventListener('playing', () => {
                    const asset = identify(element.currentSrc || element.src);
                    if (!asset || element.paused || element.ended) return;
                    if (state.playback?.audioName===asset.audioName && state.playback?.audioKind===asset.audioKind) return;
                    finish();
                    state.previous=element.currentTime;state.loopIndex=0;
                    state.playback=begin(asset,(element.duration-element.currentTime)/element.playbackRate,element.loop);
                    if (element.loop) state.unwatch=watch(check);
                });
                element.addEventListener('timeupdate',check);
                for (const event of ['pause','ended','emptied','error','abort']) element.addEventListener(event,finish);
            }
        }
        prototype.play = function (...args) {
            observeMedia(this);
            return play.apply(this, args);
        };
        if (generic && globalThis.document)
            document.addEventListener('play', event => {
                if (event.target instanceof HTMLMediaElement) observeMedia(event.target);
            }, true);
    }
    if (globalThis.AudioBufferSourceNode) {
        const prototype = AudioBufferSourceNode.prototype, start = prototype.start, stop = prototype.stop;
        prototype.stop = function (...args) {
            const result=stop.apply(this,args), state=sources.get(this);
            if (state) state.stopAt=Math.max(this.context.currentTime,Number(args[0])||0);
            return result;
        };
        prototype.start = function (...args) {
            const result = start.apply(this, args);
            const node = this, asset = buffers.get(node.buffer);
            if (!asset) return result;
            const ctx = node.context;
            const startingAt=Math.max(ctx.currentTime,Number(args[0])||0), offset=Number(args[1])||0;
            const state={stopAt:Infinity};sources.set(node,state);
            const rate=node.playbackRate.value;
            const loopEnd=node.loopEnd>node.loopStart?Math.min(node.loopEnd,node.buffer.duration):node.buffer.duration;
            const period=(loopEnd-node.loopStart)/rate;
            const first=(Math.min(node.loop?loopEnd:node.buffer.duration,node.buffer.duration)-offset)/rate;
            const firstWrap=startingAt+first;
            let playback, ended=false, loopIndex=0;
            const check = () => {
                const now=ctx.currentTime;
                if (ended || ctx.state!=='running' || now<startingAt || now>=state.stopAt) return;
                if (!playback) playback=begin(asset,first,node.loop);
                if (!node.loop || !(period>0) || now<firstWrap) return;
                const current=1+Math.floor((now-firstWrap)/period);
                if (current<=loopIndex) return;
                loopIndex=current;
                // If the renderer was paused or throttled, only report the current cycle.
                report(playback,loopIndex,firstWrap+loopIndex*period-now,true);
            };
            const unwatch=watch(check);
            node.addEventListener('ended', () => {
                ended = true;
                unwatch();ctx.removeEventListener('statechange',check);
                end(playback);
            }, {once:true});
            ctx.addEventListener('statechange',check);
            check();
            return result;
        };
    }
})();
