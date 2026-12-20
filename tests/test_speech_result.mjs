import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import test from "node:test";

// Deliberately no HTML parser: the renderer must use only safe DOM primitives.
function fixture() {
    class Element {
        constructor(tag) { this.tag = tag; this.children = []; this.style = {}; }
        set innerHTML(_) { throw new Error("HTML interpretation is forbidden"); }
        append(...nodes) { this.children.push(...nodes); }
        replaceChildren(node) { this.children = [...node.children]; }
    }
    const document = {
        createElement: (tag) => new Element(tag),
        createTextNode: (textContent) => ({ textContent }),
        createDocumentFragment: () => new Element("fragment"),
    };
    const container = new Element("div");
    container.ownerDocument = document;
    const context = { window: {} };
    vm.runInNewContext(readFileSync(new URL("../app/static/js/speech-result.js", import.meta.url), "utf8"), context);
    return { container, render: context.window.VICSpeechResult.render };
}

test("renders score and preserves feedback line breaks as text", () => {
    const { container, render } = fixture();
    render(container, { transcribed_text: "school", accuracy: 82.5, details: "first\nsecond" });
    assert.equal(container.children[1].textContent, " school");
    assert.equal(container.children[4].textContent, " 82.5점");
    assert.equal(container.children[6].textContent, "first\nsecond");
    assert.equal(container.children[6].style.whiteSpace, "pre-line");
});

test("never interprets transcription or feedback as markup", () => {
    const { container, render } = fixture();
    const payload = '<img src=x onerror="alert(1)">';
    render(container, { transcribed_text: payload, accuracy: 70, details: payload });
    assert.equal(container.children[1].textContent, " " + payload);
    assert.equal(container.children[6].textContent, payload);
    assert.ok(container.children.every((node) => node.tag !== "img"));
});

test("missing text and invalid scores do not break the recording flow", () => {
    const { container, render } = fixture();
    for (const accuracy of [undefined, null, NaN, Infinity, "<script>bad()</script>"]) {
        render(container, { accuracy });
        assert.equal(container.children[1].textContent, " ");
        assert.equal(container.children[4].textContent, " —점");
        assert.equal(container.children[6].textContent, "");
    }
});

test("a retry replaces the previous result rather than appending", () => {
    const { container, render } = fixture();
    render(container, { transcribed_text: "one", accuracy: 0 });
    render(container, { transcribed_text: "two", accuracy: 100 });
    assert.equal(container.children.length, 7);
    assert.equal(container.children[1].textContent, " two");
    assert.equal(container.children[4].textContent, " 100점");
});
