import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {test} from 'node:test';

const source = fs.readFileSync(new URL('../app/static/js/speech-player.js', import.meta.url), 'utf8');

function setup(options = {}) {
    const events = [], files = [], timers = new Map(), listeners = {};
    let timerId = 0;
    const window = {
        Audio: class {
            constructor(url) { this.src = url; this.plays = 0; this.loads = 0; files.push(this); }
            load() { this.loads++; }
            play() { this.plays++; return Promise.resolve(); }
            pause() { this.paused = true; }
            removeAttribute(name) { if (name === 'src') this.src = ''; }
        },
        setTimeout(callback) { timers.set(++timerId, callback); return timerId; },
        clearTimeout(id) { timers.delete(id); },
        addEventListener(name, callback) { (listeners[name] ||= []).push(callback); },
    };
    vm.runInNewContext(source, {window});
    const player = new window.VICSpeechPlayer({
        audioUrl: '/static/word.mp3', previewUrl: '/static/preview.mp3',
        onState: (...event) => events.push(event), ...options,
    });
    const tick = () => {
        const [id, callback] = timers.entries().next().value;
        timers.delete(id); callback();
    };
    return {window, player, files, events, timers, listeners, tick};
}

function controls() {
    const callbacks = {}, attributes = {};
    const button = {textContent: '', disabled: false,
        addEventListener: (name, callback) => { callbacks[name] = callback; },
        setAttribute: (name, value) => { attributes[name] = value; }};
    const note = {textContent: '', hidden: true, classList: {toggle() {}}};
    return {button, note, callbacks, attributes};
}

test('preload fetches audio but never plays it or completes a listen', () => {
    const x = setup();
    assert.equal(x.files.length, 1);
    assert.equal(x.files[0].preload, 'auto');
    assert.equal(x.files[0].loads, 1);
    assert.equal(x.files[0].plays, 0);
    assert.equal(x.events.length, 0);
});
test('a click preserves the approved pre-generated pacing without slowing twice', () => {
    const x = setup(), prepared = x.files[0];
    assert.equal(x.player.play('class'), true);
    assert.equal(x.player.audio, prepared);
    assert.equal(prepared.plays, 1);
    assert.equal(prepared.playbackRate, 1);
    assert.equal(prepared.preservesPitch, true);
});
test('explicit rollback playback rate is passed to the main and preview audio', () => {
    const x = setup({audioRate: .94});
    const c = controls();
    x.player.bindPreviewControls(c.button, c.note);
    assert.equal(x.files[0].playbackRate, .94);
    assert.equal(x.player.previewPlayer.audioRate, .94);
});
test('no device speech API is needed', () => {
    const x = setup();
    assert.equal(x.player.play('school'), true);
    x.files[0].onplaying(); x.files[0].onended();
    assert.equal(x.events.at(-1)[0], 'ended');
    assert.equal(x.timers.size, 0);
});
test('saved device preferences are never read, including a valid old selection', () => {
    const x = setup();
    x.window.localStorage = {getItem() { throw Error('must not read device preference'); }};
    Object.defineProperty(x.window, 'speechSynthesis', {get() { throw Error('must not access device TTS'); }});
    Object.defineProperty(x.window, 'SpeechSynthesisUtterance', {get() { throw Error('must not create device utterance'); }});
    assert.equal(x.player.play('class'), true);
    assert.equal(x.files[0].src, '/static/word.mp3');
});
test('production player contains no device synthesis or voice preference path', () => {
    assert.doesNotMatch(source, /speechSynthesis|SpeechSynthesisUtterance|localStorage|voiceURI/);
});
test('repeated listens finish exactly once and prepare the next cached audio object', () => {
    const x = setup();
    for (let i = 0; i < 20; i++) {
        x.player.play('school');
        const audio = x.player.audio;
        audio.onplaying(); audio.onended(); audio.onended();
        assert.equal(x.events.filter(e => e[0] === 'ended').length, i + 1);
        assert.equal(x.timers.size, 0);
    }
});
test('interrupted old audio cannot finish or fail its replacement', () => {
    const x = setup();
    x.player.play(); const old = x.player.audio;
    x.player.play(); const current = x.player.audio;
    old.onended(); old.onerror();
    assert.equal(x.player.audio, current);
    assert.equal(old.src, '');
    assert.equal(old.paused, true);
    assert.equal(x.events.at(-1)[0], 'loading');
});
test('an audio start timeout surfaces an error, not a completed listen', () => {
    const x = setup(); x.player.play(); x.tick();
    assert.equal(x.events.at(-1)[0], 'error');
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
    assert.equal(x.timers.size, 0);
});
test('a started playback that never ends times out without success', () => {
    const x = setup(); x.player.play(); x.player.audio.onplaying(); x.tick();
    assert.equal(x.events.at(-1)[0], 'error');
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
});
test('MP3 rejection reports failure and never changes to a device voice', async () => {
    const x = setup();
    x.files[0].play = () => Promise.reject(Error('blocked'));
    x.player.play(); await Promise.resolve(); await Promise.resolve();
    assert.equal(x.events.at(-1)[0], 'error');
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
});
test('a synchronous play exception is recoverable by another click', () => {
    const x = setup(); x.files[0].play = () => { throw Error('engine'); };
    assert.equal(x.player.play(), false);
    assert.equal(x.events.at(-1)[0], 'error');
    assert.equal(x.player.play(), true);
});
test('an unmapped word is an explicit error with no arbitrary pronunciation', () => {
    const x = setup({audioUrl: null});
    assert.equal(x.files.length, 0);
    assert.equal(x.player.play('class'), false);
    assert.equal(x.events.at(-1)[0], 'error');
});
test('missing audio support fails visibly without throwing or trying TTS', () => {
    const x = setup({audioUrl: null}); delete x.window.Audio;
    const player = new x.window.VICSpeechPlayer({audioUrl: '/word.mp3', onState: (...e) => x.events.push(e)});
    assert.equal(player.play(), false);
    assert.equal(x.events.at(-1)[0], 'error');
});
test('page navigation cancels active audio and releases preloaded resources', () => {
    const x = setup(); x.player.play(); const old = x.player.audio;
    x.listeners.pagehide[0](); old.onended();
    assert.equal(old.src, '');
    assert.equal(x.player.preloadedAudio, null);
    assert.equal(x.player.audio, null);
    assert.equal(x.timers.size, 0);
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
    assert.equal(x.player.play(), false);
});
test('navigation also releases audio when the user never pressed play', () => {
    const x = setup(); x.listeners.pagehide[0]();
    assert.equal(x.files[0].src, '');
    assert.equal(x.files[0].plays, 0);
});
test('browser back-forward cache restoration rearms the MP3 player', () => {
    const x = setup();
    x.player.play(); const previous = x.player.audio;
    x.listeners.pagehide[0]();
    x.listeners.pageshow[0]({persisted: true});
    assert.equal(x.player.play(), true);
    previous.onended();
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
    x.player.audio.onended();
    assert.equal(x.events.at(-1)[0], 'ended');
});
test('preview uses its own MP3 and never increments the lesson listen counter', () => {
    const x = setup(), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    ui.callbacks.click(); const preview = x.player.previewPlayer.audio;
    assert.equal(preview.src, '/static/preview.mp3');
    preview.onplaying(); preview.onended();
    assert.equal(x.events.filter(e => e[0] === 'ended').length, 0);
    assert.equal(ui.button.textContent, '미리 듣기');
});
test('successful preview keeps redundant voice guidance hidden throughout playback', () => {
    const x = setup(), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    ui.callbacks.click();
    const preview = x.player.previewPlayer.audio;
    for (const transition of [() => {}, () => preview.onplaying(), () => preview.onended()]) {
        transition();
        assert.equal(ui.note.textContent, '');
        assert.equal(ui.note.hidden, true);
    }
});
test('preview failures remain visible and a retry clears the error', () => {
    const x = setup(), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    ui.callbacks.click();
    x.player.previewPlayer.audio.onerror();
    assert.equal(ui.note.hidden, false);
    assert.match(ui.note.textContent, /음성을 재생하지 못했습니다/);
    ui.callbacks.click();
    assert.equal(ui.note.textContent, '');
    assert.equal(ui.note.hidden, true);
});
test('recording stop also cancels a playing preview', () => {
    const x = setup(), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    ui.callbacks.click(); const preview = x.player.previewPlayer.audio;
    x.player.stop(); preview.onended();
    assert.equal(preview.paused, true);
    assert.equal(preview.src, '');
    assert.equal(x.player.previewPlayer.audio, null);
});
test('main playback stops preview before the word is spoken', () => {
    const x = setup(), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    ui.callbacks.click(); const preview = x.player.previewPlayer.audio;
    x.player.play();
    assert.equal(preview.paused, true);
    assert.equal(x.player.audio.src, '/static/word.mp3');
});
test('a missing preview file disables its button', () => {
    const x = setup({previewUrl: null}), ui = controls();
    x.player.bindPreviewControls(ui.button, ui.note);
    assert.equal(ui.button.disabled, true);
});
test('a late rejected promise after cancellation cannot fail the new audio', async () => {
    const x = setup(); let reject;
    x.files[0].play = () => new Promise((_, no) => { reject = no; });
    x.player.play(); x.player.play(); const current = x.player.audio;
    reject(Error('cancelled')); await Promise.resolve(); await Promise.resolve();
    assert.equal(x.player.audio, current);
    assert.equal(x.events.at(-1)[0], 'loading');
});
