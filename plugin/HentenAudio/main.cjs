/* Sidecar startup: the original Electron application and its archive remain intact. */
const {app, protocol, session} = require('electron');
const path = require('node:path');
const http = require('node:http');
const {fileURLToPath} = require('node:url');
const {randomUUID} = require('node:crypto');
const config = require('./bridge-config.json');
const gameRoot = path.dirname(path.dirname(__dirname));
const archive = path.join(path.dirname(__dirname), 'DGLAB-original.asar');
const originalIndex = path.join(archive, 'dist', 'index.html');
const routes = config.generic ? new Map() : new Map([
    [originalIndex.toLowerCase(),path.join(__dirname, 'bridge-index.html')],
    [path.join(archive,'dist','assets',config.bundle).toLowerCase(),path.join(__dirname,'bridge-bundle.js')]
]);

// Keep the game's original file URLs so its relative assets still resolve inside the archive.
if (!config.generic) {
const intercept = protocol.interceptFileProtocol;
protocol.interceptFileProtocol = function (scheme, handler, ...options) {
    if (scheme !== 'file') return intercept.call(this,scheme,handler,...options);
    return intercept.call(this,scheme,(request,callback) => {
        let file;
        try { file = routes.get(path.normalize(fileURLToPath(request.url)).toLowerCase()); } catch {}
        if (file) callback({path:file});
        else handler(request,callback);
    },...options);
};
} else {
    const registered = new WeakSet();
    function preload(ses) {
        if (registered.has(ses)) return;
        const filePath = path.join(__dirname, 'preload.cjs');
        if (typeof ses.registerPreloadScript === 'function') ses.registerPreloadScript({type:'frame', filePath});
        else ses.setPreloads([...ses.getPreloads(), filePath]);
        registered.add(ses);
    }
    app.on('session-created', preload);
    app.once('ready', () => preload(session.defaultSession));
    app.on('web-contents-created', (_event, contents) => preload(contents.session));
    app.setAppPath(archive);
}

const queue = [];
let pending = false, shuttingDown = false, quitTimer;
const windows = new Set();
function flush() {
    if (pending) return;
    while (queue.length && queue[0].audioAction === 'start' && Date.now()-queue[0].queuedAt > 1500) queue.shift();
    if (!queue.length) {
        if (shuttingDown) { clearTimeout(quitTimer); app.quit(); }
        return;
    }
    const {queuedAt, ...event} = queue.shift();
    const body = JSON.stringify({...event,token:config.token,gameRoot,game:config.game || '変転の魔女',
        source:'audio',bridgeVersion:config.generic ? 'electron-1' : 'henten-2'});
    pending = true;
    const req = http.request({hostname:'127.0.0.1',port:config.port,path:'/event',method:'POST',
        headers:{'Content-Type':'application/json','Content-Length':Buffer.byteLength(body)},timeout:350},res => {
        res.resume();
    });
    req.on('timeout',()=>req.destroy());
    req.on('error',()=>{});
    req.once('close',()=>{ pending = false; flush(); });
    req.end(body);
}
function send(event) {
    if (queue.length >= 512) {
        const firstStart=queue.findIndex(item => item.audioAction==='start');
        if (firstStart<0 && event.audioAction==='start') return;
        queue.splice(Math.max(0,firstStart),1);
    }
    queue.push({...event,queuedAt:Date.now()});flush();
}
const marker = '[DGLAB-HENTEN-AUDIO]';
app.on('web-contents-created',(_event, contents) => {
    let session = randomUUID();
    const active = new Map();
    let eventId = 0;
    const sendEvent = event => send({...event,session,eventId:++eventId});
    const stopAll = () => {
        for (const item of active.values()) sendEvent({...item,audioAction:'stop'});
        active.clear();
    };
    windows.add(stopAll);
    contents.once('destroyed',()=>{stopAll();windows.delete(stopAll);});
    contents.on('render-process-gone',stopAll);
    contents.on('did-start-navigation', (_event, details, inPlace, mainFrame) => {
        const navigation = typeof _event?.isMainFrame === 'boolean' ? _event : details;
        if (typeof navigation==='object' ? navigation.isMainFrame && !navigation.isSameDocument : mainFrame && !inPlace) {
            stopAll();session=randomUUID();eventId=0;
        }
    });
    contents.on('console-message',(_event, details, legacyMessage) => {
        const message=_event?.message ?? (typeof details==='object' ? details.message : legacyMessage);
        if (typeof message!=='string' || !message.startsWith(marker) || message.length>2048) return;
        let item;
        try {
            const local = path.normalize(fileURLToPath(contents.getURL()));
            if (config.generic) {
                const relative = path.relative(gameRoot, local);
                if (!relative || relative.startsWith('..'+path.sep) || relative === '..' || path.isAbsolute(relative)) return;
            } else if (local.toLowerCase() !== originalIndex.toLowerCase()) return;
            item=JSON.parse(message.slice(marker.length));
        } catch {return;}
        if (!item || typeof item.playbackId!=='string' || !/^p\d{1,15}$/.test(item.playbackId)) return;
        if (item.audioAction==='stop') {
            const info=active.get(item.playbackId);
            if (info) {active.delete(item.playbackId);sendEvent({...info,audioAction:'stop'});}
        } else if (item.audioAction==='cycle') {
            const info=active.get(item.playbackId);
            if (info && item.loop===true && Number.isSafeInteger(item.loopIndex) && item.loopIndex>info.loopIndex) {
                info.loopIndex=item.loopIndex;
                info.durationMs=Number.isFinite(item.durationMs)?item.durationMs:null;
                sendEvent({...info,audioAction:'start'});
            }
        } else if (item.audioAction==='start' && !active.has(item.playbackId) && active.size < 512 &&
            ['se','bgm','voice','bgs','me','other'].includes(item.audioKind) && typeof item.audioName==='string' && item.audioName.length<=512 &&
            item.audioName.split('/').every(s=>s && s!=='.' && s!=='..' && !/[:\\]/.test(s))) {
            const {audioKind,audioName,playbackId,durationMs,loop}=item;
            const info={audioKind,audioName,playbackId,durationMs:Number.isFinite(durationMs)?durationMs:null,loop:!!loop,loopIndex:0};
            active.set(playbackId,info);
            sendEvent({...info,audioAction:'start'});
        }
    });
});
app.on('before-quit',event=>{
    if (shuttingDown) return;
    for (const stopAll of windows) stopAll();
    if (pending || queue.length) {
        event.preventDefault();shuttingDown=true;
        quitTimer=setTimeout(()=>app.quit(),1000);
    }
});

require(path.join(archive, config.generic ? config.main : 'electron/main.cjs'));
