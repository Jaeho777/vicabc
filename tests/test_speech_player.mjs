import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {test} from 'node:test';

const source = fs.readFileSync(new URL('../app/static/js/speech-player.js', import.meta.url), 'utf8');
function setup() {
    const events = [], timers = new Map(), listeners = {}, spoken = [];
    let nextTimer = 0;
    const synth = {
        paused: false, speaking: false, pending: false, cancels: 0, resumes: 0,
        voices: [{lang:'en-US',name:'Online',localService:false}, {lang:'en-US',name:'Installed',localService:true}],
        getVoices() { return this.voices; },
        cancel() { this.cancels++; this.speaking=false; this.pending=false; },
        resume() { this.resumes++; this.paused=false; },
        speak(utterance) { spoken.push(utterance); },
    };
    const window = {
        speechSynthesis: synth,
        SpeechSynthesisUtterance: class { constructor(text) { this.text=text; } },
        setTimeout(fn) { timers.set(++nextTimer,fn); return nextTimer; },
        clearTimeout(id) { timers.delete(id); },
        addEventListener(type,fn) { listeners[type]=fn; },
    };
    vm.runInNewContext(source,{window,document:{visibilityState:'visible'}});
    const player = new window.VICSpeechPlayer({onState:(...event)=>events.push(event)});
    const tick = () => { const first=timers.entries().next().value; assert.ok(first); timers.delete(first[0]); first[1](); };
    return {window,synth,spoken,player,events,timers,listeners,tick};
}

test('repeated playback retains current utterance and prefers an installed English voice',()=>{
    const x=setup();
    for(let i=0;i<30;i++) {
        assert.equal(x.player.play(`word ${i}`),true);
        const utterance=x.spoken.at(-1);
        assert.equal(x.player.utterance,utterance);
        assert.equal(utterance.voice.name,'Installed');
        utterance.onstart(); utterance.onend();
        assert.equal(x.events.at(-1)[0],'ended');
        assert.equal(x.player.utterance,null);
        assert.equal(x.timers.size,0);
    }
});
test('paused speech is resumed before speaking; cancel does not need to unpause it',()=>{
    const x=setup(); x.synth.paused=true; x.synth.pending=true;
    x.player.play('book');
    assert.equal(x.synth.cancels,1); assert.equal(x.synth.resumes,1); assert.equal(x.synth.paused,false);
});
test('late events from interrupted playback cannot finish or fail its replacement',()=>{
    const x=setup(); x.player.play('first');const previous=x.spoken.at(-1);
    x.player.play('second');const current=x.spoken.at(-1);
    previous.onerror({error:'canceled'});previous.onend();
    assert.equal(x.player.utterance,current); assert.equal(x.events.at(-1)[0],'loading');
    current.onend();assert.equal(x.events.at(-1)[0],'ended');
});
test('a start timeout retries once without changing the chosen voice then surfaces a recoverable error',()=>{
    const x=setup();x.player.play('book');x.tick();
    assert.equal(x.spoken.length,2);assert.equal(x.spoken[1].voice.name,'Installed');
    x.tick();assert.equal(x.events.at(-1)[0],'error');assert.equal(x.timers.size,0);
    x.player.play('again');x.spoken.at(-1).onend();assert.equal(x.events.at(-1)[0],'ended');
});
test('a playback that starts but never ends times out without reporting success',()=>{
    const x=setup();x.player.play('book');x.spoken.at(-1).onstart();x.tick();
    assert.equal(x.events.at(-1)[0],'error');assert.equal(x.events.filter(e=>e[0]==='ended').length,0);
});
test('unsupported speech and thrown engine errors are visible, not completed listens',()=>{
    const x=setup();delete x.window.speechSynthesis;
    assert.equal(x.player.play('book'),false);assert.equal(x.events.at(-1)[0],'error');
    const y=setup();y.synth.speak=()=>{throw Error('engine unavailable');};
    assert.equal(y.player.play('book'),false);assert.equal(y.events.at(-1)[0],'error');
});
test('voices that arrive after page load are discovered on the next user click',()=>{
    const x=setup();const voices=x.synth.voices;x.synth.voices=[];
    x.player.play('first');assert.equal(x.spoken.at(-1).voice,undefined);x.spoken.at(-1).onend();
    x.synth.voices=voices;x.player.play('second');assert.equal(x.spoken.at(-1).voice.name,'Installed');
});
test('page navigation cancels audio, clears timers and ignores delayed callbacks',()=>{
    const x=setup();x.player.play('book');const utterance=x.spoken.at(-1);x.listeners.pagehide();
    assert.equal(x.player.utterance,null);assert.equal(x.timers.size,0);
    utterance.onend();assert.equal(x.events.filter(e=>e[0]==='ended').length,0);
});

test('Samantha is preferred to an old default or novelty voices when available',()=>{
    const x=setup();x.synth.voices=[
        {name:'Albert',lang:'en-US',localService:true},
        {name:'Grandpa',lang:'en-US',localService:true},
        {name:'Samantha',lang:'en-US',localService:true},
        {name:'한국어',lang:'ko-KR',localService:true},
    ];
    x.player.play('book');assert.equal(x.spoken.at(-1).voice.name,'Samantha');
    assert.equal(x.player.englishVoices().length,3);
});
test('explicit selection persists across player instances and uses the selected accent',()=>{
    const x=setup();x.synth.voices=[
        {name:'Samantha',lang:'en-US',voiceURI:'samantha',localService:true},
        {name:'Karen',lang:'en-AU',voiceURI:'karen',localService:true},
    ];
    const key=x.player.voiceKey(x.synth.voices[1]);
    x.window.localStorage={getItem:()=>key};
    x.player.play('book');assert.equal(x.spoken.at(-1).voice.name,'Karen');assert.equal(x.spoken.at(-1).lang,'en-AU');
    const next=new x.window.VICSpeechPlayer();next.play('next word');
    assert.equal(x.spoken.at(-1).voice.name,'Karen');
});
test('a missing saved voice falls back to the preferred available English voice',()=>{
    const x=setup();x.synth.voices=[{name:'Samantha',lang:'en-US',localService:true}];
    x.window.localStorage={getItem:()=>'{"removed":true}'};
    x.player.play('book');assert.equal(x.spoken.at(-1).voice.name,'Samantha');
});
test('blocked preference storage does not block selection or playback',()=>{
    const x=setup();x.synth.voices=[{name:'Samantha',lang:'en-US',localService:true}];
    x.window.localStorage={getItem(){throw Error('storage blocked');}};
    x.player.voicePreference=x.player.voiceKey(x.synth.voices[0]);
    assert.equal(x.player.play('book'),true);assert.equal(x.spoken.at(-1).voice.name,'Samantha');
});

function addAudio(x) {
    const files=[];
    x.window.Audio=class {
        constructor(url){this.src=url;files.push(this);}
        play(){return Promise.resolve();}
        pause(){this.paused=true;}
        removeAttribute(){this.src='';}
        load(){}
    };
    const player=new x.window.VICSpeechPlayer({commonVoice:true,audioUrl:'/static/common.mp3',onState:(...e)=>x.events.push(e)});
    return {player,files};
}
test('common MP3 is slightly slower without changing pitch',()=>{
    const x=setup(),{player,files}=addAudio(x);
    player.play('school');
    assert.equal(files[0].playbackRate,0.94);
    assert.equal(files[0].preservesPitch,true);
});
test('device fallback uses the slightly slower English rate',()=>{
    const x=setup(); x.player.play('school');
    assert.equal(x.spoken.at(-1).rate,0.76);
});
test('common MP3 playback works without any device speech synthesis support',()=>{
    const x=setup(),{player,files}=addAudio(x);delete x.window.speechSynthesis;delete x.window.SpeechSynthesisUtterance;
    assert.equal(player.play('book'),true);assert.equal(files[0].src,'/static/common.mp3');
    files[0].onplaying();files[0].onended();assert.equal(x.events.at(-1)[0],'ended');assert.equal(x.spoken.length,0);
});
test('an unavailable saved device voice returns to the common MP3 shown in the picker',()=>{
    const x=setup(),{player,files}=addAudio(x);
    x.window.localStorage={getItem:()=>'{"removed":true}'};
    assert.equal(player.play('book'),true);assert.equal(files[0].src,'/static/common.mp3');
    assert.equal(x.spoken.length,0);
});
test('MP3 cancellation ignores delayed ended events and clears the old file',()=>{
    const x=setup(),{player,files}=addAudio(x);player.play('book');const old=files[0];player.play('book');
    old.onended();assert.equal(x.events.at(-1)[0],'loading');assert.equal(old.paused,true);assert.equal(old.src,'');
    files[1].onended();assert.equal(x.events.at(-1)[0],'ended');
});
test('a rejected audio play never silently falls back to a different device voice',async()=>{
    const x=setup(),{player,files}=addAudio(x);
    x.window.Audio.prototype.play=()=>Promise.reject(Error('blocked'));
    player.play('book');await Promise.resolve();await Promise.resolve();
    assert.equal(x.events.at(-1)[0],'error');assert.equal(x.spoken.length,0);assert.equal(files[0].paused,true);
});
test('an unmapped word in common mode reports a missing file rather than an arbitrary voice',()=>{
    const x=setup();const player=new x.window.VICSpeechPlayer({commonVoice:true,onState:(...e)=>x.events.push(e)});
    assert.equal(player.play('book'),false);assert.equal(x.events.at(-1)[0],'error');assert.equal(x.spoken.length,0);
});
