import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("../app/static/site/study.js", import.meta.url), "utf8");
const cut = (start, end) => source.slice(source.indexOf(start), source.indexOf(end));
const { similarity } = new Function(cut("function sameness", "function setupWord") + "; return { similarity };")();
const { writingScore } = new Function(cut("const wordsOf", "const bits") + "; return { writingScore };")();

test("VOCA spelling score is the edit distance over the longer word", () => {
    assert.equal(similarity("family", "family"), 100);
    assert.equal(similarity("famly", "family"), 83);
    assert.equal(similarity("", "family"), 0);
    assert.equal(similarity("엄마", "어머니"), 0);
});

test("Village writing score is 35% matching words and 65% word order", () => {
    const answer = "Who is she? She is my sister.";
    assert.equal(writingScore(answer, "who is she she is my sister").score, 100);
    const partial = writingScore(answer, "she is my sister");
    assert.deepEqual([partial.order, partial.score], [57, 63]);
    assert.deepEqual(partial.miss, ["who", "she", "is"]);
    assert.equal(writingScore(answer, "banana").score, 0);
    assert.deepEqual(writingScore(answer, "banana").extra, ["banana"]);
});

test("Story writing score averages the sentences between full stops", () => {
    const { storyScore } = new Function(cut("function sameness", "function setupWord") + cut("function storyScore", "function setupTale") + "; return { storyScore };")();
    assert.equal(storyScore("god made light. it was good.", "god made light. it was good."), 100);
    assert.equal(storyScore("god made light.", "god made light. it was good."), 50);
    assert.equal(storyScore("", "빛이 생겼어요."), 0);
    assert.equal(storyScore("빛이 생겼어요", "빛이 생겼어요."), 100);
});

test("Story quiz ignores case, punctuation and curly quotes but not wrong words", () => {
    const { right } = new Function(cut("const plain", "function setupQuiz") + "; return { right };")();
    const rewrite = { a: [["She is not the real mother.", "She isn’t the real mother."]] };
    assert.ok(right(rewrite, ["she isn't the real mother"]));
    assert.ok(!right(rewrite, ["She is the real mother."]));
    assert.ok(right({ a: [["entered"], ["walked"]] }, [" Entered ", "walked."]));
    assert.ok(!right({ a: [["entered"], ["walked"]] }, ["walked", "entered"]));
    assert.ok(right({ o: ["my", "mine"], a: 1 }, [1]) && !right({ o: ["my", "mine"], a: 1 }, [0]));
    const capital = { case: 1, a: [["Abraham"]] };
    assert.ok(right(capital, ["God told Abraham"]) && !right(capital, ["God told abraham"]));
});

test("recognised speech is only ever inserted as text", () => {
    for (const unsafe of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"]) {
        assert.ok(!source.includes(unsafe), unsafe);
    }
});
