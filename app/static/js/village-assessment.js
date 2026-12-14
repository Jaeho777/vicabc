/* Server-authoritative course assessment. Never insert ASR text as HTML. */
(() => {
    "use strict";
    const root = document.getElementById("course-assessment");
    const initial = document.getElementById("assessment-state");
    if (!root || !initial) return;
    let state = JSON.parse(initial.textContent);
    const el = id => document.getElementById("assessment-" + id);
    let recorder = null, timer = null, busy = false;

    function render() {
        el("position").textContent = state.completed ? "평가 완료" : `${state.revision + 1} / ${state.question_count}번 문제`;
        el("prompt").textContent = state.completed ? "모든 문제에 응답했습니다." : state.prompt;
        el("controls").hidden = state.completed;
        el("retry").hidden = !state.completed;
        const history = el("history");
        history.replaceChildren();
        for (const answer of state.results) {
            const row = document.createElement("li");
            row.className = "mb-3";
            const question = document.createElement("strong");
            question.textContent = `레슨 ${answer.lesson} · ${answer.score}점 · ${answer.prompt}`;
            const response = document.createElement("p");
            response.className = "mb-1";
            response.textContent = `인식한 답변: ${answer.response || "(인식된 말 없음)"}`;
            const expected = document.createElement("p");
            expected.className = "text-muted small";
            expected.textContent = `교재 응답: ${answer.expected}`;
            row.append(question, response, expected);
            history.append(row);
        }
        if (state.completed) {
            el("result").hidden = false;
            el("result").className = "alert " + (state.passed ? "alert-success" : "alert-warning");
            el("result").textContent = `${state.course_label} · 평균 ${state.score}점 · ${state.passed ? "인증완료" : "추가 연습 필요"}`;
        }
    }

    async function submit(blob) {
        busy = true;
        el("record").disabled = true;
        el("message").textContent = "답변을 처리하고 있습니다. 잠시 기다려 주세요.";
        const body = new FormData();
        body.append("audio", blob, "answer.webm");
        body.append("revision", String(state.revision));
        body.append("csrf_token", el("csrf").value);
        try {
            const response = await fetch(root.dataset.answerUrl, {method: "POST", body});
            if (!(response.headers.get("Content-Type") || "").includes("application/json")) {
                throw new Error("로그인 상태와 연결을 확인한 뒤 화면을 새로고침해 주세요.");
            }
            const data = await response.json();
            if (!response.ok || !data.success) throw new Error(data.error || "처리하지 못했습니다. 새로고침해 주세요.");
            state = data;
            render();
            el("message").textContent = state.completed ? "평가 결과가 저장되었습니다." : "저장되었습니다. 다음 질문을 듣고 답해 주세요.";
        } catch (error) {
            el("message").textContent = error.message;
        } finally {
            busy = false;
            el("record").disabled = false;
        }
    }

    function stop() {
        if (!recorder || recorder.state !== "recording") return;
        clearTimeout(timer);
        recorder.stop();
        recorder.stream.getTracks().forEach(track => track.stop());
        el("stop").disabled = true;
    }

    el("record").addEventListener("click", async () => {
        if (busy || state.completed) return;
        busy = true;
        el("record").disabled = true;
        let stream;
        try {
            if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error("이 브라우저는 녹음을 지원하지 않습니다. 최신 Chrome 또는 Safari를 이용해 주세요.");
            window.speechSynthesis?.cancel();
            stream = await navigator.mediaDevices.getUserMedia({audio: true});
            recorder = new MediaRecorder(stream);
            const chunks = [];
            recorder.addEventListener("dataavailable", event => chunks.push(event.data));
            recorder.addEventListener("stop", () => submit(new Blob(chunks, {type: recorder.mimeType || "audio/webm"})), {once: true});
            recorder.start();
            el("stop").disabled = false;
            el("message").textContent = "녹음 중 · 최대 20초 후 자동 제출됩니다.";
            timer = setTimeout(stop, 20000);
        } catch (error) {
            stream?.getTracks().forEach(track => track.stop());
            busy = false;
            el("record").disabled = false;
            el("message").textContent = error.message || "마이크 권한을 확인해 주세요.";
        }
    });
    el("stop").addEventListener("click", stop);
    el("listen").addEventListener("click", () => {
        if (!window.speechSynthesis) {
            el("message").textContent = "질문 읽기를 지원하지 않는 브라우저입니다. 표시된 질문을 읽어 주세요.";
            return;
        }
        window.speechSynthesis.cancel();
        const speech = new SpeechSynthesisUtterance(state.prompt);
        speech.lang = "en-US";
        speech.rate = 0.85;
        window.speechSynthesis.speak(speech);
    });
    window.addEventListener("pagehide", () => {
        clearTimeout(timer);
        recorder?.stream.getTracks().forEach(track => track.stop());
    });
    render();
})();
