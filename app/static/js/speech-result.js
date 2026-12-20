/* Shared VOCA result rendering. Server/transcription strings are plain text. */
(function (global) {
    "use strict";

    function render(container, result) {
        const document = container.ownerDocument;
        const fragment = document.createDocumentFragment();

        function line(label, value) {
            const heading = document.createElement("strong");
            heading.textContent = label;
            fragment.append(heading, document.createTextNode(" " + value), document.createElement("br"));
        }

        line("인식된 텍스트:", String(result.transcribed_text ?? ""));
        const score = Number.isFinite(result.accuracy) ? result.accuracy : "—";
        line("정확도:", `${score}점`);
        const details = document.createElement("div");
        details.className = "mt-2 small text-muted";
        details.style.whiteSpace = "pre-line";
        details.textContent = String(result.details ?? "");
        fragment.append(details);
        container.replaceChildren(fragment);
    }

    global.VICSpeechResult = Object.freeze({ render });
})(window);
