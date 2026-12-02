const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');
const source = fs.readFileSync('plugin/DungeonTextBridge.js', 'utf8');

test('heartbeat snapshots track live sounds and page reload closes its session once', () => {
    let heartbeat;
    const listeners = {};
    function Audio() { this._totalTime=5; this._pitch=1; }
    Audio.prototype._startPlaying=function(){};
    Audio.prototype.stop=function(){};
    const manager={createBuffer(){return new Audio();}};
    const {sent}=context(null,undefined,{AudioManager:manager,WebAudio:Audio,
        process:{pid:1234},
        setInterval(fn,delay){ if(delay===1000) heartbeat=fn; },
        window:{addEventListener(name,fn){listeners[name]=fn;}}});
    const buffer=manager.createBuffer('bgs','loop');
    buffer._startPlaying(true,0);
    const identity=sent[0].body.playbackId;
    assert.equal(sent[0].body.processId,1234);
    assert.equal(sent[0].body.sessionHeartbeat,true);
    heartbeat();
    assert.equal(sent[1].body.source,'lifecycle');
    assert.equal(sent[1].body.action,'heartbeat');
    assert.deepEqual(Array.from(sent[1].body.activePlaybackIds),[identity]);
    buffer.stop();
    heartbeat();
    assert.equal(sent.at(-1).body.activePlaybackIds.length,0);
    listeners.beforeunload();
    assert.equal(sent.at(-1).body.action,'closed');
    const count=sent.length;
    listeners.pagehide();
    assert.equal(sent.length,count);
});

test('RPG tools modify battle skills and only the matching loaded inventory', () => {
    function SceneMap() {}
    function Party() { this.counts = {}; this.battle = true; }
    Party.prototype.inBattle = function () { return this.battle; };
    Party.prototype.maxItems = () => 99;
    Party.prototype.numItems = function (item) { return this.counts[item.id] || 0; };
    Party.prototype.gainItem = function (item, count) {
        this.counts[item.id] = Math.max(0, Math.min(this.maxItems(item), this.numItems(item) + count));
    };
    const unit = () => ({hp:100, clearResult(){ this.actionResult = {}; }, result(){ return this.actionResult; },
                         setHp(hp){ this.hp = hp; }});
    const player = unit(), enemy = unit(), ally = unit();
    player.opponentsUnit = () => ({aliveMembers: () => [enemy].filter(member => member.hp > 0)});
    function Action(id) { this.id = id; }
    Action.prototype.isSkill = () => true;
    Action.prototype.item = function () { return {id:this.id}; };
    Action.prototype.subject = () => player;
    Action.prototype.makeTargets = () => [ally];
    Action.prototype.apply = () => 'original';
    Action.prototype.itemCnt = () => 0.5;
    Action.prototype.itemMrf = () => 0.5;
    Action.prototype.isCertainHit = () => false;
    const party = new Party(), scene = { _scene: new SceneMap() };
    const profiles = {Port:'17321',Token:'secret',GameRoot:'D:\\qa\\RPG'};
    const pills = {id:1,name:'Potion'}, other = {id:2,name:'Other'};
    let sync;
    let reply = {active:true, needCatalogue:true, skills:{1:'kill', 2:'suicide'}};
    const {environment, sent} = context(null, profiles, {
        Game_Action:Action, Game_Party:Party, Scene_Map:SceneMap, SceneManager:scene,
        require:name=>name==='path'?require('node:path').win32:{existsSync:p=>p==='D:\\qa\\RPG\\data\\System.json'},
        $dataSkills:[null,{id:1,name:'Hit'},{id:2,name:'Sacrifice'}],
        $dataItems:[null,pills,other], $gameParty:party, setInterval(fn){ sync=fn; },
        XMLHttpRequest:function(){
            this.open=(method,url)=>{this.url=url;};
            this.setRequestHeader=()=>{};
            this.send=body=>{sent.push(JSON.parse(body));this.status=200;this.responseText=JSON.stringify(reply);this.onloadend();};
        }
    });
    sync();
    assert.equal(new Action(3).apply(ally), 'original');
    const kill = new Action(1), suicide = new Action(2);
    assert.equal(kill.makeTargets()[0], enemy);
    assert.equal(kill.itemCnt(), 0);
    assert.equal(kill.isCertainHit(), true);
    kill.apply(enemy);
    assert.equal(enemy.hp, 0);
    assert.equal(ally.hp, 100);
    assert.equal(player.hp, 100);
    assert.equal(suicide.makeTargets()[0], player);
    suicide.apply(ally);
    assert.equal(player.hp, 0);
    reply.item = {id:'queued',party:sent[0].party,itemId:1};
    sync();
    assert.equal(sent[1].catalogue.items[0][1], 'Potion');
    assert.equal(party.numItems(pills), 999);
    assert.equal(party.maxItems(other), 99);
    party.gainItem(pills,-1);
    sync();
    assert.equal(party.numItems(pills),998);
    assert.equal(sent[2].ack.count,999);
    reply.item = {id:'outdated',party:sent[0].party,itemId:1};
    const anotherSave = environment.$gameParty = new Party();
    sync();
    assert.equal(anotherSave.numItems(pills),0);
    // Restoring a skill uses the engine's original behaviour.
    reply = {active:true, needCatalogue:false, skills:{}};
    sync();
    assert.equal(kill.apply(enemy), 'original');
});

function context(original, params = {Port:'17321', Token:'secret'}, additions = {}) {
    const sent = [];
    function Message() {}
    Message.prototype.startMessage = original || function() {
        this._textState = {text:'\x1bC[2]对话 ♥\x1bI[12]'};
        return 'original-result';
    };
    const environment = {
        Window_Message: Message,
        PluginManager: {parameters:()=>params},
        $gameMessage: {allText:()=> '原文 ♥'},
        $dataSystem: {gameTitle:'测试游戏'},
        $gameMap: {mapId:()=>3}, Utils: {RPGMAKER_NAME:'MV'},
        console: {warn:()=>{}},
        XMLHttpRequest: function() {
            this.open=(method,url)=>{this.url=url;};
            this.setRequestHeader=()=>{};
            this.send=body=>{sent.push({url:this.url, body:JSON.parse(body)}); this.onloadend();};
        }
    };
    Object.assign(environment, additions);
    vm.runInNewContext(source, environment);
    return {Message, sent, environment};
}

test('preserves original behavior and reports converted dialogue and icons',()=>{
    const {Message,sent}=context();
    assert.equal(new Message().startMessage(),'original-result');
    assert.equal(sent.length,1);
    assert.equal(sent[0].body.text,'对话 ♥<icon:12>');
    assert.equal(sent[0].body.raw,'原文 ♥');
    assert.equal(sent[0].body.token,'secret');
    assert.equal(sent[0].url,'http://127.0.0.1:17321/event');
});

test('NW app URLs use installed root instead of resolving a relative URL against cwd',()=>{
    const path=require('node:path').win32;
    const params={Port:'17321',Token:'secret',GameRoot:'D:\\games\\亚麻衣2'};
    const {Message,sent}=context(null,params,{
        location:{href:'app://./www/index.html',pathname:'/www/index.html'},
        require:name=>name==='path'?path:{existsSync:p=>p==='D:\\games\\亚麻衣2\\www\\data\\System.json'}
    });
    new Message().startMessage();
    assert.equal(sent[0].body.gameRoot,params.GameRoot);
});

test('file URLs identify the actual game after a directory move',()=>{
    const path=require('node:path').win32;
    const {Message,sent}=context(null,{Port:'17321',Token:'secret',GameRoot:'D:\\old'}, {
        location:{href:'file:///D:/new%20game/www/index.html',pathname:'/D:/new%20game/www/index.html'},
        require:name=>name==='path'?path:{existsSync:p=>p==='D:\\new game\\www\\data\\System.json'}
    });
    new Message().startMessage();
    assert.equal(sent[0].body.gameRoot,'D:\\new game');
});

test('mixed dialogue colors retain exact text spans and color resets',()=>{
    const {Message,sent}=context(function(){this._textState={text:'白字\x1bC[27]发情\x1bC[0]挑逗'};});
    const win=new Message();
    win.textColor=i=>i===27?'#ff80ff':'#ffffff';
    win.startMessage();
    assert.deepEqual(sent[0].body.colorRuns,[{text:'白字',color:'#ffffff'},{text:'发情',color:'#ff80ff'},{text:'挑逗',color:'#ffffff'}]);
});

test('synchronous popup capture uses actual custom default font color',()=>{
    function Bitmap(){this.textColor='#ff80ff';}
    Bitmap.prototype.drawText=function(){return 'drawn';};
    const ticker={show(text){new Bitmap().drawText(text);}};
    const {sent}=context(null,undefined,{Bitmap,TickerManager:ticker});
    ticker.show('实际粉色');
    assert.deepEqual(sent[0].body.colorRuns,[{text:'实际粉色',color:'#ff80ff'}]);
});

function audioContext() {
    function Audio(url) { this.url=url; this.ready=true; this.starts=0; }
    Audio.prototype._startPlaying=function(loop,offset) { this.starts++; return 'started'; };
    Audio.prototype.play=function(loop,offset) {
        if(this.ready) return this._startPlaying(loop,offset);
        this.waiting=[loop,offset];
    };
    Audio.prototype.loaded=function() { this.ready=true; if(this.waiting) this.play(...this.waiting); };
    const manager={createBuffer(folder,name){ return new Audio('audio/'+folder+'/'+name+'.ogg'); }};
    const html={_startPlaying(){ return 'html-started'; }};
    return {...context(null, undefined, {AudioManager:manager,WebAudio:Audio,Html5Audio:html}), manager, Audio, html};
}

test('preloading audio produces no event; playback reports exact category and name once',()=>{
    const {manager,sent}=audioContext();
    const buffer=manager.createBuffer('se','Voice_01');
    assert.equal(sent.length,0);
    assert.equal(buffer.play(false,0),'started');
    assert.equal(sent.length,1);
    assert.equal(sent[0].body.source,'audio');
    assert.equal(sent[0].body.audioKind,'se');
    assert.equal(sent[0].body.audioName,'Voice_01');
    assert.equal(buffer.starts,1);
});

test('delayed load only emits when playback starts and cached sounds report each replay',()=>{
    const {manager,sent}=audioContext();
    const buffer=manager.createBuffer('se','cached');
    buffer.ready=false;
    buffer.play(false,0);
    assert.equal(sent.length,0);
    buffer.loaded();
    buffer.play(false,0);
    assert.deepEqual(sent.map(x=>x.body.audioAction),['start','stop','start']);
    assert.notEqual(sent[0].body.playbackId,sent[2].body.playbackId);
    assert.equal(sent[0].body.playbackId,sent[1].body.playbackId);
});

test('looping music records a start rather than each loop and supports MZ folder suffix',()=>{
    const {manager,sent}=audioContext();
    const music=manager.createBuffer('bgm/','Battle1');
    music.play(true,3);
    assert.equal(sent.length,1);
    assert.equal(sent[0].body.audioKind,'bgm');
    assert.equal(sent[0].body.loop,true);
    assert.equal(sent[0].body.offset,3);
});

test('audio duration reflects decoded length, pitch and playback offset',()=>{
    const {manager,sent}=audioContext();
    const voice=manager.createBuffer('se','Voice');
    voice._totalTime=5;
    voice._pitch=2;
    voice.play(false,1);
    assert.equal(sent[0].body.durationMs,2000);
});

function lifecycleContext() {
    const timers=new Map();let serial=0;
    function Audio(url){this._url=url;this._totalTime=50;}
    Audio.prototype._startPlaying=function(loop,offset){return 'started';};
    Audio.prototype.stop=function(){return 'stopped';};
    Audio.prototype.destroy=function(){this.stop();return 'destroyed';};
    Audio.prototype.fadeOut=function(seconds){return seconds;};
    Audio.prototype.fadeIn=function(seconds){return seconds;};
    const manager={createBuffer(folder,name){return new Audio('audio/'+folder+'/'+name+'.ogg');}};
    const env=context(null,undefined,{AudioManager:manager,WebAudio:Audio,
        setTimeout:(callback,delay)=>{const id=++serial;timers.set(id,{callback,delay});return id;},
        clearTimeout:id=>timers.delete(id)});
    return {...env,Audio,manager,timers};
}

test('stopped BGS ends exactly its playback, and repeated stops or unloaded buffers emit nothing',()=>{
    const {manager,sent}=lifecycleContext();
    const voice=manager.createBuffer('bgs','Long');
    voice.stop();assert.equal(sent.length,0);
    voice._startPlaying(true,0);voice.stop();voice.destroy();
    assert.deepEqual(sent.map(x=>x.body.audioAction),['start','stop']);
    assert.equal(sent[0].body.playbackId,sent[1].body.playbackId);
    voice._startPlaying(true,0);
    assert.notEqual(sent[0].body.playbackId,sent[2].body.playbackId);
    const file=(process.env.DGLAB_TEST_MV_MANAGERS || '');
    if(file && fs.existsSync(file)){
        const body=fs.readFileSync(file,'utf8').match(/AudioManager\.stopBgs = function\(\) \{([\s\S]*?)\n\};/);
        manager.stopBgs=new Function(body[1]);manager._bgsBuffer=voice;
        manager.stopBgs();assert.equal(sent.at(-1).body.audioAction,'stop');
        assert.equal(sent.at(-1).body.playbackId,sent[2].body.playbackId);
    }
});

test('fade stops at silence, while restart and fade-in cannot be ended by an old timer',()=>{
    const {manager,sent,timers}=lifecycleContext();
    const buffer=manager.createBuffer('bgs','Long');buffer._startPlaying(true,0);
    buffer.fadeOut(2);assert.equal(sent.length,1);
    let timer=[...timers.values()][0];assert.equal(timer.delay,2000);
    timer.callback();assert.equal(sent[1].body.audioAction,'stop');
    buffer._startPlaying(true,0);buffer.fadeOut(3);
    timer=[...timers.values()][0];buffer._startPlaying(true,0);
    const count=sent.length;timer.callback();assert.equal(sent.length,count);
    buffer.fadeOut(1);assert.equal(timers.size,1);buffer.fadeIn(1);assert.equal(timers.size,0);
});

test('MZ offset-only start uses engine loop state and preserves the correct remaining duration',()=>{
    function Audio(){this._loop=true;this._totalTime=50;this._pitch=1;}
    Audio.prototype._startPlaying=function(offset){return offset;};
    Audio.prototype.stop=function(){};
    const manager={createBuffer(){return new Audio();}};
    const {sent}=context(null,undefined,{AudioManager:manager,WebAudio:Audio,Utils:{RPGMAKER_NAME:'MZ'}});
    const buffer=manager.createBuffer('bgs','Long');assert.equal(buffer._startPlaying(10),10);
    assert.equal(sent[0].body.loop,true);assert.equal(sent[0].body.offset,10);
    assert.equal(sent[0].body.durationMs,40000);buffer.stop();assert.equal(sent[1].body.audioAction,'stop');
});

test('HTML audio looping end does not stop vibration; non-loop end does',()=>{
    const html={_audioElement:{loop:true,duration:50},_startPlaying(){},stop(){},
        _onEnded(){if(!this._audioElement.loop)this.stop();}};
    const manager={createBuffer(){return html;}};
    const {sent}=context(null,undefined,{Html5Audio:html,AudioManager:manager});
    manager.createBuffer('bgm','Long')._startPlaying(true,0);
    html._onEnded();assert.equal(sent.length,1);
    html._audioElement.loop=false;html._onEnded();
    assert.deepEqual(sent.map(x=>x.body.audioAction),['start','stop']);
});

test('pending local HTTP serializes rapid start-stop events instead of dropping the stop',()=>{
    const requests=[];const sent=[];
    function Audio(){}
    Audio.prototype._startPlaying=function(){};Audio.prototype.stop=function(){};
    const manager={createBuffer(){return new Audio();}};
    context(null,undefined,{AudioManager:manager,WebAudio:Audio,XMLHttpRequest:function(){
        requests.push(this);this.open=()=>{};this.setRequestHeader=()=>{};
        this.send=body=>sent.push(JSON.parse(body));}});
    const buffer=manager.createBuffer('bgs','Long');
    buffer._startPlaying(true,0);buffer.stop();buffer._startPlaying(true,0);buffer.stop();
    assert.equal(requests.length,1);
    for(let i=0;i<4;i++)requests[i].onloadend();
    assert.deepEqual(sent.map(x=>x.audioAction),['start','stop','start','stop']);
    assert.equal(sent[0].playbackId,sent[1].playbackId);assert.equal(sent[2].playbackId,sent[3].playbackId);
});

test('queued stale starts are discarded on reconnect while their stops are retained',()=>{
    let now=0;const requests=[],sent=[];
    function Audio(){}
    Audio.prototype._startPlaying=function(){};Audio.prototype.stop=function(){};
    const manager={createBuffer(){return new Audio();}};
    context(null,undefined,{Date:{now:()=>now},AudioManager:manager,WebAudio:Audio,XMLHttpRequest:function(){
        requests.push(this);this.open=()=>{};this.setRequestHeader=()=>{};
        this.send=body=>sent.push(JSON.parse(body));}});
    const a=manager.createBuffer('bgs','First');a._startPlaying(true,0);a.stop();
    const b=manager.createBuffer('bgs','Stale');b._startPlaying(true,0);b.stop();
    now=3000;
    for(let i=0;i<3;i++)requests[i].onloadend();
    assert.deepEqual(sent.map(x=>[x.audioAction,x.audioName]),[['start','First'],['stop','First'],['stop','Stale']]);
});

test('battle, changed help and visible CommonPopup text are separate categories',()=>{
    function Battle() {}
    Battle.prototype.addText=function(text){this.last=text;};
    function Help() {}
    Help.prototype.setText=function(text){this._text=text;};
    function Popup() {}
    Popup.prototype.setMembers=function(arg){this._arg=arg;};
    const popupWindow={convertEscapeCharacters:x=>x.replace(/\\C/g,'\x1bC'),textColor:()=> '#ff0000'};
    const {sent}=context(null,undefined,{Window_BattleLog:Battle,Window_Help:Help,Sprite_Popup:Popup,
        CommonPopupManager:{window:()=>popupWindow}});
    new Battle().addText('技能提示');
    const help=new Help(); help.setText('说明'); help.setText('说明');
    new Popup().setMembers({text:'\\C[2]小字提示'});
    assert.deepEqual(sent.map(x=>x.body.messageKind),['battle','help','popup']);
    assert.equal(sent[2].body.text,'小字提示');
    assert.equal(sent[2].body.color,'#ff0000');
});

test('Yamai 2 ticker, live comments and dynamic text pictures are captured without duplicate redraws',()=>{
    const ticker={show(text){return 'ticker-result';}};
    const comments={show(text){return 'comment-result';}};
    function Picture() {}
    Picture.prototype.makeDynamicBitmap=function(){};
    const {sent}=context(null,undefined,{TickerManager:ticker,LCM:comments,Sprite_Picture:Picture,
        $gameParty:{inBattle:()=>false},$gameVariables:{value:id=>id===5?'提示':0}});
    assert.equal(ticker.show('\\C[2]\\V[5]'),'ticker-result');
    comments.show('评论提示');
    const picture=new Picture(); picture.dTextInfo={value:'图文提示'};
    picture.makeDynamicBitmap(); picture.makeDynamicBitmap();
    picture.dTextInfo.value='图文变化'; picture.makeDynamicBitmap();
    assert.deepEqual(sent.map(x=>x.body.text),['提示','评论提示','图文提示','图文变化']);
    assert.ok(sent.every(x=>x.body.messageKind==='popup'));
});

test('battle redirected through ticker emits only one battle message',()=>{
    const ticker={show(text){}};
    function Battle() {}
    Battle.prototype.addText=function(text){ticker.show(text);};
    const {sent}=context(null,undefined,{TickerManager:ticker,Window_BattleLog:Battle,$gameParty:{inBattle:()=>true}});
    new Battle().addText('战斗技能提示');
    assert.equal(sent.length,1);
    assert.equal(sent[0].body.messageKind,'battle');
});

test('text and audio share unique sequential event identifiers',()=>{
    const {manager,Message,sent}=audioContext();
    manager.createBuffer('se','sample').play(false,0);
    new Message().startMessage();
    assert.equal(sent.length,2);
    assert.notEqual(sent[0].body.eventId,sent[1].body.eventId);
    assert.equal(sent[0].body.session,sent[1].body.session);
});

test('audio errors propagate and untagged custom buffers remain unobserved',()=>{
    const {Audio,sent}=audioContext();
    const buffer=new Audio('custom.ogg');
    buffer.play(false,0);
    assert.equal(sent.length,0);
    function Broken() {}
    Broken.prototype._startPlaying=function(){ throw new Error('audio error'); };
    const manager={createBuffer(){ return new Broken(); }};
    context(null,undefined,{AudioManager:manager,WebAudio:Broken});
    assert.throws(()=>manager.createBuffer('se','bad')._startPlaying(),/audio error/);
});

test('voice, nested voice and numbered audio folders report actual starts once',()=>{
    const {manager,Audio,sent}=audioContext();
    manager.createBuffer('voice','line').play(false,0);
    manager.createBuffer('voice/actor01','line').play(false,0);
    manager.createBuffer('001','line').play(false,0);
    const direct=new Audio('file:///D:/game/www/audio/voice/actor02/%E5%A3%B0%E9%9F%B3.ogg_');
    direct.play(false,0);
    assert.deepEqual(sent.map(x=>[x.body.audioKind,x.body.audioName]),[
        ['voice','line'],['voice','actor01/line'],['other','001/line'],['voice','actor02/声音']]);
});

test('Kubel AudioVoice real factory is observed without AudioManager interception',t=>{
    const file=(process.env.DGLAB_TEST_AUDIOVOICE_PLUGIN || '');
    if(!file || !fs.existsSync(file)){t.skip('Optional owned game fixture not configured');return;}
    const script=fs.readFileSync(file,'utf8');
    const factory=script.match(/AudioVoice\.createBuffer = function\(([^)]*)\) \{([\s\S]*?)\n\};/);
    assert.ok(factory);
    function Audio(url){this._url=url;this._totalTime=2;}
    Audio.prototype._startPlaying=function(){return 'started';};
    const voice={_path:'audio/',audioFileExt:()=>'.ogg',shouldUseHtml5Audio:()=>false};
    voice.createBuffer=new Function('WebAudio','Html5Audio',`return function(${factory[1]}){${factory[2]}}`)(Audio,{});
    const {sent}=context(null,undefined,{AudioVoice:voice,WebAudio:Audio});
    const buffer=voice.createBuffer('voice/actor01','sample');
    assert.equal(sent.length,0);buffer._startPlaying(false,0);
    assert.equal(sent.length,1);assert.equal(sent[0].body.audioName,'actor01/sample');
    assert.equal(sent[0].body.audioKind,'voice');assert.equal(sent[0].body.durationMs,2000);
});

test('streaming audio uses field loop and offset when start has no arguments',()=>{
    const {manager,sent}=audioContext();
    const buffer=manager.createBuffer('voice','streamed');
    buffer._loop=true;buffer._offset=1;buffer._pitch=2;buffer._totalTime=5;
    buffer._startPlaying();
    assert.equal(sent[0].body.loop,true);assert.equal(sent[0].body.offset,1);
    assert.equal(sent[0].body.durationMs,2000);
});

test('Torigoya actual drawItem captures notification text, color and translated drawing',t=>{
    const file=(process.env.DGLAB_TEST_NOTIFY_PLUGIN || '');
    if(!file || !fs.existsSync(file)){t.skip('Optional owned game fixture not configured');return;}
    const script=fs.readFileSync(file,'utf8');
    const body=script.match(/            drawItem\(\) \{([\s\S]*?)\n            \}/);
    assert.ok(body);
    function Bitmap(){this.textColor='#ff80ff';}
    Bitmap.prototype.drawText=function(text){this.last=text;};
    function Notify(){}
    Notify.prototype.drawItem=new Function(body[1]);
    Notify.prototype.messageRect=()=>({x:0,y:0,width:500});
    Notify.prototype.drawTextEx=function(text){new Bitmap().drawText('莉莉的动作变得激烈起来…');};
    const {sent}=context(null,undefined,{Bitmap,Torigoya:{NotifyMessage:{Window:Notify}}});
    const win=new Notify();win._notifyItem={message:'\\C[27]リリィの動きが激しくなる…',icon:0};
    assert.equal(sent.length,0);win.drawItem();
    assert.equal(sent.length,1);assert.equal(sent[0].body.messageKind,'popup');
    assert.equal(sent[0].body.text,'莉莉的动作变得激烈起来…');
    assert.equal(sent[0].body.raw,'\\C[27]リリィの動きが激しくなる…');
    assert.equal(sent[0].body.colorRuns[0].color,'#ff80ff');
});

test('selected game audio manager functions report real starts including static cached sounds',t=>{
    const path=(process.env.DGLAB_TEST_MV_JS_DIR || '');
    if (!path || !fs.existsSync(path+'rpg_managers.js')){t.skip('Optional owned game fixture not configured');return;}
    const managers=fs.readFileSync(path+'rpg_managers.js','utf8');
    const core=fs.readFileSync(path+'rpg_core.js','utf8');
    const {Audio,manager,sent,environment}=audioContext();
    manager._path='audio/'; manager._seBuffers=[]; manager._staticBuffers=[]; manager._seVolume=100;
    manager.audioFileExt=()=>'.ogg'; manager.shouldUseHtml5Audio=()=>false;
    manager.isStaticSe=name=>manager._staticBuffers.some(buffer=>buffer._reservedSeName===name);
    Audio.prototype.isPlaying=function(){return this.starts>0;};
    Audio.prototype.stop=function(){this.starts=0;};
    Audio.prototype.isReady=()=>true;
    // Retain the observed createBuffer wrapper and use actual high-level game methods.
    for (const name of ['playSe','playStaticSe','loadStaticSe','updateSeParameters','updateBufferParameters']) {
        const body=managers.match(new RegExp('AudioManager\\.'+name+' = function\\(([^)]*)\\) \\{([\\s\\S]*?)\\n\\};'));
        assert.ok(body,name);
        manager[name]=new Function(body[1],body[2]);
    }
    const play=core.match(/WebAudio\.prototype\.play = function\(([^)]*)\) \{([\s\S]*?)\n\};/);
    Audio.prototype.play=new Function('WebAudio',`return function(${play[1]}){${play[2]}}`)(Audio);
    manager.loadStaticSe({name:'Cursor1',volume:90,pitch:100,pan:0});
    assert.equal(sent.length,0);
    manager.playStaticSe({name:'Cursor1',volume:90,pitch:100,pan:0});
    manager.playStaticSe({name:'Cursor1',volume:90,pitch:100,pan:0});
    manager.playSe({name:'Voice1',volume:90,pitch:100,pan:0});
    assert.deepEqual(sent.filter(item=>item.body.audioAction==='start').map(item=>item.body.audioName),['Cursor1','Cursor1','Voice1']);
});

test('identical dialogue on distinct starts has distinct event identifiers',()=>{
    const {Message,sent}=context();
    const window=new Message(); window.startMessage(); window.startMessage();
    assert.equal(sent[0].body.session,sent[1].body.session);
    assert.notEqual(sent[0].body.eventId,sent[1].body.eventId);
});

test('missing token disables observer while preserving game',()=>{
    const {Message,sent}=context(null,{Port:'17321',Token:''});
    assert.equal(new Message().startMessage(),'original-result');
    assert.equal(sent.length,0);
});

test('game exceptions are not swallowed by observer',()=>{
    const {Message}=context(()=>{throw new Error('game error');});
    assert.throws(()=>new Message().startMessage(),/game error/);
});

test('original MV 1.6.1 startMessage from selected game can be wrapped',t=>{
    const path=(process.env.DGLAB_TEST_MV_WINDOWS || '');
    if (!path || !fs.existsSync(path)){t.skip('Optional owned game fixture not configured');return;}
    const core=fs.readFileSync(path,'utf8');
    const code=core.match(/Window_Message\.prototype\.startMessage = function\(\) \{([\s\S]*?)\n\};/)[1];
    const original=new Function('$gameMessage',`return function(){${code}}`)({allText:()=> '实际核心测试 ♡'});
    const {Message,sent}=context(original);
    const window=new Message();
    window.convertEscapeCharacters=x=>x;
    for(const method of ['newPage','updatePlacement','updateBackground','open']) window[method]=()=>{};
    window.startMessage();
    assert.equal(sent[0].body.text,'实际核心测试 ♡');
});
