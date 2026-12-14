/* Shared MP3 playback with optional device voices and bounded recovery. */
"use strict";

window.VICSpeechPlayer = class {
    constructor({onState = () => {}, rate = 0.76, audioRate = 0.94, commonVoice = false, audioUrl = null, previewUrl = null} = {}) {
        this.onState = onState;
        this.rate = rate;
        this.audioRate = audioRate;
        this.utterance = null;
        this.generation = 0;
        this.timer = null;
        this.commonVoice = commonVoice;
        this.audioUrl = audioUrl;
        this.previewUrl = previewUrl;
        this.audio = null;
        this.cleanup = () => this.stop();
        window.addEventListener("pagehide", this.cleanup);
    }

    clearTimer() {
        window.clearTimeout(this.timer);
        this.timer = null;
    }

    englishVoices() {
        const voices = window.speechSynthesis?.getVoices() || [];
        const friendly = /\b(ava|samantha|aria|jenny|zira|jane|emma|amy|joanna|salli|karen|moira|serena|susan|hazel|libby|sonia|tessa|female)\b/i;
        const novelty = /\b(albert|grandpa|grandma|bad news|good news|bahh|bells|boing|bubbles|cellos|jester|junior|organ|ralph|superstar|trinoids|whisper|wobble|zarvox)\b/i;
        const rank = voice => (friendly.test(voice.name) ? 0 : novelty.test(voice.name) ? 100 : 20)
            + (/^en[-_]US$/i.test(voice.lang) ? 0 : 5) + (voice.localService ? 0 : 1);
        return voices.filter(voice => /^en([-_]|$)/i.test(voice.lang))
            .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name));
    }

    voiceKey(voice) {
        return JSON.stringify({uri: voice.voiceURI || "", name: voice.name, lang: voice.lang});
    }

    savedVoiceKey() {
        if (this.voicePreference !== undefined) return this.voicePreference;
        try { return window.localStorage.getItem("vicabc.speech.voice.v1") || ""; }
        catch (_error) { return this.voicePreference || ""; }
    }

    selectedVoice() {
        const voices = this.englishVoices();
        return voices.find(voice => this.voiceKey(voice) === this.savedVoiceKey()) || voices[0];
    }

    bindVoiceControls(select, button, note) {
        if (!select || !button) return;
        this.previewPlayer = new window.VICSpeechPlayer({rate: 0.85, audioRate: this.audioRate, commonVoice: this.commonVoice, audioUrl: this.previewUrl, onState(state, message) {
            const busy = state === "loading" || state === "playing";
            button.textContent = busy ? "재생 중" : "미리 듣기";
            button.setAttribute("aria-busy", String(busy));
            if (note) {
                note.textContent = state === "error" ? message : "기본은 모든 기기에서 같은 여성 음성입니다.";
                note.classList.toggle("text-danger", state === "error");
            }
        }});
        const refresh = () => {
            const voices = this.englishVoices();
            const automatic = document.createElement("option");
            automatic.value = "";
            automatic.textContent = this.commonVoice ? "공통 여성 음성 · 모든 기기 동일"
                : voices.length ? `자동 선택 · ${voices[0].name}` : "기본 영어 음성";
            select.replaceChildren(automatic);
            for (const voice of voices) {
                const option = document.createElement("option");
                option.value = this.voiceKey(voice);
                option.textContent = `기기 음성 · ${voice.name} (${voice.lang})`;
                select.appendChild(option);
            }
            select.value = voices.some(voice => this.voiceKey(voice) === this.savedVoiceKey()) ? this.savedVoiceKey() : "";
            select.disabled = false;
            button.disabled = !this.previewUrl && (!window.speechSynthesis || !window.SpeechSynthesisUtterance);
        };
        select.addEventListener("change", () => {
            this.stop();
            this.previewPlayer.stop();
            this.voicePreference = select.value;
            this.previewPlayer.voicePreference = select.value;
            try { window.localStorage.setItem("vicabc.speech.voice.v1", select.value); }
            catch (_error) { /* Playback still uses the choice for this page. */ }
            this.onState("idle", "음성을 변경했습니다. 듣기 버튼을 눌러주세요.");
        });
        button.addEventListener("click", () => {
            this.stop();
            this.previewPlayer.play("Hello! Let's learn English together.");
        });
        window.speechSynthesis?.addEventListener?.("voiceschanged", refresh);
        refresh();
    }

    stop() {
        this.generation += 1;
        this.clearTimer();
        const active = this.utterance;
        this.utterance = null;
        if (this.audio) {
            const audio = this.audio;
            this.audio = null;
            audio.pause();
            audio.removeAttribute("src");
            audio.load();
        }
        const synth = window.speechSynthesis;
        if (synth && (active || synth.speaking || synth.pending)) {
            synth.cancel();
        }
        this.onState("idle", "");
    }

    play(text) {
        if (this.previewPlayer) this.previewPlayer.stop();
        this.stop();
        const hasSavedVoice = this.englishVoices().some(voice => this.voiceKey(voice) === this.savedVoiceKey());
        if (this.commonVoice && !hasSavedVoice) {
            if (!this.audioUrl) {
                this.onState("error", "이 단어의 공통 음성이 아직 준비되지 않았습니다. 다른 음성을 선택하거나 관리자에게 알려주세요.");
                return false;
            }
            return this.playAudio(this.audioUrl);
        }
        if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) {
            this.onState("error", "이 브라우저는 발음 재생을 지원하지 않습니다. Chrome 또는 Safari에서 열어주세요.");
            return false;
        }
        if (typeof text !== "string" || !text.trim()) {
            this.onState("error", "재생할 단어가 없습니다.");
            return false;
        }
        return this.speak(text.trim(), 0);
    }

    playAudio(url) {
        const token = ++this.generation;
        const audio = new window.Audio(url);
        audio.playbackRate = this.audioRate;
        audio.preservesPitch = true;
        this.audio = audio;
        const fail = () => {
            if (token !== this.generation) return;
            this.stop();
            this.onState("error", "음성을 재생하지 못했습니다. 인터넷·기기 소리를 확인하고 듣기 버튼을 다시 눌러주세요.");
        };
        audio.onplaying = () => {
            if (token !== this.generation) return;
            this.clearTimer();
            this.onState("playing", "발음을 재생하고 있습니다.");
            this.timer = window.setTimeout(fail, 30000);
        };
        audio.onended = () => {
            if (token !== this.generation) return;
            this.clearTimer();
            this.audio = null;
            this.generation += 1;
            this.onState("ended", "발음 재생을 마쳤습니다.");
        };
        audio.onerror = fail;
        this.onState("loading", "발음을 준비하고 있습니다.");
        this.timer = window.setTimeout(fail, 15000);
        // Called synchronously from a button click, including mobile Safari.
        try {
            const playing = audio.play();
            if (playing && typeof playing.catch === "function") playing.catch(fail);
        }
        catch (_error) { fail(); return false; }
        return true;
    }

    speak(text, attempt) {
        const synth = window.speechSynthesis;
        const token = ++this.generation;
        const utterance = new window.SpeechSynthesisUtterance(text);
        // Keep a strong reference until end/error, including across asynchronous events.
        this.utterance = utterance;
        utterance.lang = "en-US";
        utterance.rate = this.rate;
        utterance.pitch = 1;

        const fail = (message) => {
            if (token !== this.generation) return;
            this.stop();
            this.onState("error", message);
        };
        utterance.onstart = () => {
            if (token !== this.generation) return;
            this.clearTimer();
            this.onState("playing", "발음을 재생하고 있습니다.");
            this.timer = window.setTimeout(() => fail("발음 재생이 멈췄습니다. 듣기 버튼을 다시 눌러주세요."),
                Math.min(30000, Math.max(8000, text.length * 180)));
        };
        utterance.onend = () => {
            if (token !== this.generation) return;
            this.clearTimer();
            this.utterance = null;
            this.generation += 1;
            this.onState("ended", "발음 재생을 마쳤습니다.");
        };
        utterance.onerror = (event) => {
            const messages = {
                "not-allowed": "발음 재생이 차단되었습니다. 듣기 버튼을 다시 눌러주세요.",
                "language-unavailable": "영어 음성을 찾지 못했습니다. 기기의 영어 음성 설정을 확인해주세요.",
                "voice-unavailable": "선택한 음성을 사용할 수 없습니다. 듣기 버튼을 다시 눌러주세요.",
                "audio-busy": "다른 앱이 소리를 사용하고 있습니다. 잠시 후 다시 눌러주세요.",
                "network": "음성 재생 연결에 실패했습니다. 인터넷 연결을 확인하고 다시 눌러주세요.",
            };
            fail(messages[event.error] || "발음을 재생하지 못했습니다. 기기 소리를 확인하고 듣기 버튼을 다시 눌러주세요.");
        };
        utterance.onpause = () => {
            if (token === this.generation && document.visibilityState !== "hidden") synth.resume();
        };

        this.onState("loading", "발음을 준비하고 있습니다.");
        try {
            // Preserve the chosen voice on retries instead of reverting to an old default.
            const voice = this.selectedVoice();
            if (voice) {
                utterance.voice = voice;
                utterance.lang = voice.lang;
            }
            // cancel() does not reset a browser's paused state.
            synth.resume();
            this.timer = window.setTimeout(() => {
                if (token !== this.generation) return;
                if (attempt === 0) {
                    this.stop();
                    this.speak(text, 1);
                } else {
                    fail("음성이 시작되지 않았습니다. 듣기 버튼을 다시 누르거나 브라우저의 영어 음성 설정을 확인해주세요.");
                }
            }, 4000);
            synth.speak(utterance);
            if (synth.paused) synth.resume();
            return true;
        } catch (_error) {
            fail("발음을 재생하지 못했습니다. 듣기 버튼을 다시 눌러주세요.");
            return false;
        }
    }
};
