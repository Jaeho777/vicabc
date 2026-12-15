/* VOCA uses the same packaged MP3 on every device. No device TTS fallback. */
"use strict";

window.VICSpeechPlayer = class {
    constructor({onState = () => {}, audioRate = 1, audioUrl = null, previewUrl = null} = {}) {
        this.onState = onState;
        this.audioRate = audioRate;
        this.audioUrl = audioUrl;
        this.previewUrl = previewUrl;
        this.audio = null;
        this.generation = 0;
        this.timer = null;
        this.disposed = false;
        this.preloadedAudio = this.prepareAudio();
        window.addEventListener("pagehide", () => this.dispose());
        window.addEventListener("pageshow", event => {
            if (!event.persisted || !this.disposed) return;
            this.disposed = false;
            this.preloadedAudio = this.prepareAudio();
        });
    }

    prepareAudio() {
        if (this.disposed || !this.audioUrl || typeof window.Audio !== "function") return null;
        try {
            const audio = new window.Audio(this.audioUrl);
            audio.preload = "auto";
            audio.playbackRate = this.audioRate;
            audio.preservesPitch = true;
            audio.load();
            return audio;
        } catch (_error) {
            return null;
        }
    }

    clearTimer() {
        window.clearTimeout(this.timer);
        this.timer = null;
    }

    releaseAudio(audio) {
        if (!audio) return;
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
    }

    stop({preload = true} = {}) {
        this.generation += 1;
        this.clearTimer();
        if (this.previewPlayer) this.previewPlayer.stop({preload});
        if (this.audio) {
            this.releaseAudio(this.audio);
            this.audio = null;
            if (preload && !this.preloadedAudio) this.preloadedAudio = this.prepareAudio();
        }
        this.onState("idle", "");
    }

    dispose() {
        this.disposed = true;
        this.stop({preload: false});
        this.releaseAudio(this.preloadedAudio);
        this.preloadedAudio = null;
        if (this.previewPlayer) this.previewPlayer.dispose();
    }

    play() {
        this.stop();
        if (this.disposed) return false;
        if (!this.audioUrl) {
            this.onState("error", "이 단어의 영어 음원이 아직 준비되지 않았습니다. 관리자에게 알려주세요.");
            return false;
        }
        const audio = this.preloadedAudio || this.prepareAudio();
        this.preloadedAudio = null;
        if (!audio) {
            this.onState("error", "음원을 재생할 수 없습니다. 브라우저를 새로고침한 뒤 다시 눌러주세요.");
            return false;
        }
        this.audio = audio;
        const token = ++this.generation;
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
            this.releaseAudio(audio);
            this.preloadedAudio = this.prepareAudio();
            this.onState("ended", "발음 재생을 마쳤습니다.");
        };
        audio.onerror = fail;
        this.onState("loading", "발음을 준비하고 있습니다.");
        this.timer = window.setTimeout(fail, 15000);
        // Playback stays synchronous with the user's click (mobile Safari).
        try {
            const playing = audio.play();
            if (playing && typeof playing.catch === "function") playing.catch(fail);
        } catch (_error) {
            fail();
            return false;
        }
        return true;
    }

    bindPreviewControls(button, note) {
        if (!button) return;
        this.previewPlayer = new window.VICSpeechPlayer({
            audioRate: this.audioRate,
            audioUrl: this.previewUrl,
            onState(state, message) {
                const busy = state === "loading" || state === "playing";
                button.textContent = busy ? "재생 중" : "미리 듣기";
                button.setAttribute("aria-busy", String(busy));
                if (note) {
                    const failed = state === "error";
                    note.textContent = failed ? message : "";
                    note.hidden = !failed;
                    note.classList.toggle("text-danger", failed);
                }
            },
        });
        button.disabled = !this.previewUrl;
        button.addEventListener("click", () => {
            this.stop();
            this.previewPlayer.play();
        });
    }
};
