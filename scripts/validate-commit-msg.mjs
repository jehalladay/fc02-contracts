#!/usr/bin/env node
/**
 * validate-commit-msg.mjs — enforce the commit convention for this package.
 *
 * Checks three things:
 *   1. The header is a Conventional Commits header.
 *   2. The body carries the seven narrative sections, in order, each filled.
 *   3. The prose obeys the mechanical parts of ASD-STE100 Simplified
 *      Technical English.
 *
 * Deliberately dependency free. The commit-msg hook must work before anyone
 * installs dependencies, so this file uses only the Node standard library. It is
 * also why there is no commitlint here: the section and STE rules need a custom
 * checker either way, and one checker cannot disagree with itself.
 *
 * Usage:
 *   node scripts/validate-commit-msg.mjs .git/COMMIT_EDITMSG
 *
 * Exit codes: 0 = valid, 1 = invalid, 2 = could not read the message file.
 */

import { readFileSync } from "node:fs";
import process from "node:process";
import { pathToFileURL } from "node:url";

/** Conventional Commits types this package allows. */
export const ALLOWED_TYPES = [
  "feat",
  "fix",
  "docs",
  "style",
  "refactor",
  "perf",
  "test",
  "build",
  "ci",
  "chore",
  "revert",
];

/** The narrative sections every commit body must carry, in this order. */
export const REQUIRED_SECTIONS = [
  "Problem",
  "Root cause",
  "Solution",
  "Red-green testing",
  "Provenance",
  "Risks",
  "Urgency",
];

/** Maximum width of the header line, per Conventional Commits practice. */
export const MAX_HEADER_LENGTH = 72;

/** Maximum width of a body line. Long unbreakable tokens are exempt. */
export const MAX_BODY_LINE_LENGTH = 72;

/** STE keeps sentences short. This is the descriptive-text ceiling. */
export const MAX_SENTENCE_WORDS = 25;

const HEADER_PATTERN = new RegExp(`^(${ALLOWED_TYPES.join("|")})(\\(([^()]+)\\))?(!)?: (.+)$`);

/**
 * Commit messages git generates or that are not final. These skip every check:
 * a merge or a revert message is not ours to shape, and a fixup is squashed
 * into its target before it ever reaches history.
 */
const EXEMPT_PATTERNS = [/^Merge /, /^Revert "/, /^fixup! /, /^squash! /, /^amend! /];

/** Contractions STE forbids, mapped to the full form to use instead. */
const CONTRACTIONS = new Map([
  ["can't", "cannot"],
  ["cannot've", "cannot have"],
  ["won't", "will not"],
  ["don't", "do not"],
  ["doesn't", "does not"],
  ["didn't", "did not"],
  ["isn't", "is not"],
  ["aren't", "are not"],
  ["wasn't", "was not"],
  ["weren't", "were not"],
  ["hasn't", "has not"],
  ["haven't", "have not"],
  ["hadn't", "had not"],
  ["shouldn't", "should not"],
  ["couldn't", "could not"],
  ["wouldn't", "would not"],
  ["mustn't", "must not"],
  ["it's", "it is"],
  ["that's", "that is"],
  ["there's", "there is"],
  ["here's", "here is"],
  ["what's", "what is"],
  ["let's", "let us"],
  ["we're", "we are"],
  ["they're", "they are"],
  ["you're", "you are"],
  ["we've", "we have"],
  ["they've", "they have"],
  ["you've", "you have"],
  ["i've", "I have"],
  ["we'll", "we will"],
  ["they'll", "they will"],
  ["you'll", "you will"],
  ["it'll", "it will"],
  ["we'd", "we would"],
  ["they'd", "they would"],
  ["you'd", "you would"],
]);

/**
 * Abbreviations that end in a period but do not end a sentence. Without these
 * the sentence splitter would cut "e.g. the loader" into two fragments and
 * undercount the real sentence length.
 */
const ABBREVIATIONS = new Set(["e.g.", "i.e.", "etc.", "vs.", "cf.", "approx.", "no.", "fig."]);

/**
 * The comment character this repository uses, set by scripts/setup-git.sh.
 *
 * It is NOT `#`. Git strips every line that starts with the comment character
 * when it cleans up an edited message, and the body headings start with `##`,
 * so a `#` comment character would delete the whole narrative. setup-git.sh sets it.
 */
export const COMMENT_CHAR = ";";

/**
 * Strip comment lines and normalise line endings.
 *
 * Git strips comments itself when it cleans up a message from the editor, but
 * `git commit -m` and `-F` use the `whitespace` cleanup mode, which does not.
 * So the comment lines can still reach the hook, and must be dropped here.
 *
 * Only a comment character followed by whitespace or an end of line counts, so
 * a `## Problem` heading is content and survives.
 */
export function stripComments(text) {
  const commentLine = new RegExp(`^${COMMENT_CHAR}(\\s|$)`);
  return text
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .filter((line) => !commentLine.test(line))
    .join("\n");
}

/** True when the message is one git generated and we must not police. */
export function isExempt(header) {
  return EXEMPT_PATTERNS.some((pattern) => pattern.test(header));
}

/** Check the Conventional Commits header. Returns a list of problems. */
export function validateHeader(header) {
  const problems = [];
  const match = HEADER_PATTERN.exec(header);

  if (match === null) {
    problems.push(
      `header must be "<type>(<scope>): <subject>" with type one of: ${ALLOWED_TYPES.join(", ")}\n` +
        `  got: ${header}`,
    );
    return problems;
  }

  if (header.length > MAX_HEADER_LENGTH) {
    problems.push(`header is ${header.length} characters, the limit is ${MAX_HEADER_LENGTH}`);
  }

  const scope = match[3];
  if (scope !== undefined && !/^[a-z0-9][a-z0-9._/-]*$/.test(scope)) {
    problems.push(`scope "${scope}" must be lower case, and may use . _ / and -`);
  }

  const subject = match[5];
  if (subject.endsWith(".")) {
    problems.push("subject must not end with a period");
  }
  if (/^[A-Z]/.test(subject)) {
    problems.push(`subject must start in lower case, got: ${subject}`);
  }

  return problems;
}

/**
 * Split the body into its `## Heading` sections.
 *
 * Returns the headings in the order they appear, and the content under each.
 * Content stops at the next heading, so a trailing footer block belongs to the
 * last section.
 */
export function parseSections(bodyLines) {
  const order = [];
  const content = new Map();
  let current = null;

  for (const line of bodyLines) {
    const heading = /^##\s+(.+?)\s*$/.exec(line);
    if (heading !== null) {
      current = heading[1];
      order.push(current);
      content.set(current, []);
      continue;
    }
    if (current !== null) content.get(current).push(line);
  }

  return { order, content };
}

/** True when a section body is the sanctioned "does not apply" escape. */
export function isNotApplicable(lines) {
  const text = lines.join(" ").trim();
  // Accept a hyphen, an en dash, or an em dash as the separator, then require a
  // reason of real length: "N/A" on its own is exactly what this forbids.
  const match = /^N\/A\s*[-–—:]\s*(.+)$/i.exec(text);
  return match !== null && match[1].trim().length >= 10;
}

/** Check that the seven sections are present, in order, and filled. */
export function validateSections(bodyLines) {
  const problems = [];
  const { order, content } = parseSections(bodyLines);

  const present = order.filter((heading) => REQUIRED_SECTIONS.includes(heading));
  const missing = REQUIRED_SECTIONS.filter((heading) => !order.includes(heading));

  if (missing.length > 0) {
    let problem = `body is missing these sections: ${missing.map((h) => `## ${h}`).join(", ")}`;
    // A body with prose but no headings at all is the signature of a git that
    // still treats `#` as the comment character: it deleted every `## Heading`
    // line on the way out of the editor. Name that cause, it is not obvious.
    if (order.length === 0 && bodyLines.join("").trim().length > 0) {
      problem +=
        "\n  No `## Heading` survived. If you wrote them, git stripped them as" +
        "\n  comments. Run `bash scripts/setup-git.sh` to set core.commentChar.";
    }
    problems.push(problem);
  }

  // Only judge order once every section exists, otherwise a single missing
  // section reports twice and buries the real fix.
  if (missing.length === 0) {
    const expected = REQUIRED_SECTIONS.join(" -> ");
    const actual = present.join(" -> ");
    if (expected !== actual) {
      problems.push(`sections are out of order\n  expected: ${expected}\n  got:      ${actual}`);
    }
  }

  for (const heading of REQUIRED_SECTIONS) {
    const lines = content.get(heading);
    if (lines === undefined) continue;
    const text = lines.join("\n").trim();
    if (text.length === 0) {
      problems.push(`## ${heading} is empty. Fill it, or write "N/A - <reason>"`);
      continue;
    }
    if (/^N\/A\b/i.test(text) && !isNotApplicable(lines)) {
      problems.push(`## ${heading} says N/A without a reason. Write "N/A - <reason>"`);
    }
  }

  return problems;
}

/**
 * Drop fenced code blocks from a line list.
 *
 * The STE rules govern prose. Code, logs, and command lines inside a fence keep
 * their own form, so they must not be measured.
 */
export function stripFences(lines) {
  const kept = [];
  let inFence = false;
  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      inFence = !inFence;
      continue;
    }
    if (!inFence) kept.push(line);
  }
  return kept;
}

/** Remove inline code spans so identifiers are not measured as prose. */
function stripInlineCode(line) {
  return line.replace(/`[^`]*`/g, "");
}

/** Length of the longest whitespace-free token on a line. */
function longestToken(line) {
  return line
    .trim()
    .split(/\s+/)
    .reduce((longest, token) => Math.max(longest, token.length), 0);
}

/** Check body line width, exempting lines that cannot be wrapped. */
export function validateLineWidth(bodyLines) {
  const problems = [];
  for (const [index, line] of stripFences(bodyLines).entries()) {
    if (line.length <= MAX_BODY_LINE_LENGTH) continue;
    // A URL or a single long token cannot be broken without corrupting it.
    if (/https?:\/\//.test(line)) continue;
    if (longestToken(line) > MAX_BODY_LINE_LENGTH) continue;
    problems.push(`body line ${index + 1} is ${line.length} characters, the limit is ${MAX_BODY_LINE_LENGTH}`);
  }
  return problems;
}

/** Find forbidden contractions in the prose. */
export function validateContractions(bodyLines) {
  const problems = [];
  const seen = new Set();

  for (const line of stripFences(bodyLines)) {
    const prose = stripInlineCode(line);
    // Match the apostrophe forms only, so a possessive like "the loader's" is
    // still caught when it is a contraction and left alone when it is not.
    for (const raw of prose.match(/\b[A-Za-z]+['’][A-Za-z]+\b/g) ?? []) {
      const normalised = raw.toLowerCase().replace(/’/g, "'");
      const replacement = CONTRACTIONS.get(normalised);
      if (replacement === undefined || seen.has(normalised)) continue;
      seen.add(normalised);
      problems.push(`STE forbids the contraction "${raw}". Write "${replacement}"`);
    }
  }

  return problems;
}

/**
 * Split prose into sentences.
 *
 * A period ends a sentence only when it follows a word and precedes whitespace
 * or the end of the text. Known abbreviations and dotted tokens such as
 * `build.sh` or `1.0` do not end a sentence.
 */
export function splitSentences(prose) {
  const sentences = [];
  const tokens = prose.split(/\s+/).filter((token) => token.length > 0);
  let current = [];

  for (const token of tokens) {
    current.push(token);
    if (!/[.?!]["')\]]?$/.test(token)) continue;
    if (ABBREVIATIONS.has(token.toLowerCase())) continue;
    // "build.sh" or "1.0" have a period inside the token, not at its end.
    const stripped = token.replace(/["')\]]+$/, "");
    if (/[.][A-Za-z0-9]/.test(stripped)) continue;
    sentences.push(current.join(" "));
    current = [];
  }

  if (current.length > 0) sentences.push(current.join(" "));
  return sentences;
}

/** Count the words in a sentence, ignoring bullet and heading markers. */
function countWords(sentence) {
  return sentence
    .replace(/^[-*•]\s+/, "")
    .split(/\s+/)
    .filter((token) => /[A-Za-z0-9]/.test(token)).length;
}

/** Check the STE sentence-length ceiling. */
export function validateSentenceLength(bodyLines) {
  const problems = [];
  // Measure each line's prose on its own. A body line break is a deliberate
  // wrap, and joining lines would invent sentences that span two bullets.
  for (const line of stripFences(bodyLines)) {
    const prose = stripInlineCode(line).trim();
    if (prose.length === 0 || prose.startsWith("##")) continue;
    for (const sentence of splitSentences(prose)) {
      const words = countWords(sentence);
      if (words <= MAX_SENTENCE_WORDS) continue;
      problems.push(`STE limits a sentence to ${MAX_SENTENCE_WORDS} words, this one has ${words}:\n  ${sentence}`);
    }
  }
  return problems;
}

/**
 * Validate a complete commit message.
 *
 * Returns `{ exempt, problems }`. An exempt message always has no problems.
 */
export function validateCommitMessage(text) {
  const cleaned = stripComments(text);
  const lines = cleaned.split("\n");
  const header = (lines[0] ?? "").trim();

  if (header.length === 0) {
    return { exempt: false, problems: ["commit message is empty"] };
  }
  if (isExempt(header)) {
    return { exempt: true, problems: [] };
  }

  const problems = validateHeader(header);

  if (lines.length < 2 || lines[1].trim().length !== 0) {
    problems.push("the header must be followed by one blank line, then the body");
  }

  const bodyLines = lines.slice(2);
  if (bodyLines.join("").trim().length === 0) {
    problems.push(`body is required, with these sections: ${REQUIRED_SECTIONS.map((h) => `## ${h}`).join(", ")}`);
    return { exempt: false, problems };
  }

  problems.push(
    ...validateSections(bodyLines),
    ...validateLineWidth(bodyLines),
    ...validateContractions(bodyLines),
    ...validateSentenceLength(bodyLines),
  );

  return { exempt: false, problems };
}

/** CLI entry point. Reads the message file git passes to the hook. */
function main(argv) {
  const path = argv[2];
  if (path === undefined) {
    process.stderr.write("usage: validate-commit-msg.mjs <commit-msg-file>\n");
    return 2;
  }

  let text;
  try {
    text = readFileSync(path, "utf8");
  } catch (error) {
    process.stderr.write(`cannot read ${path}: ${error.message}\n`);
    return 2;
  }

  const { problems } = validateCommitMessage(text);
  if (problems.length === 0) return 0;

  process.stderr.write(`\nCommit message rejected. ${problems.length} problem(s):\n\n`);
  for (const problem of problems) process.stderr.write(`  * ${problem}\n`);
  process.stderr.write(
    "\nThe template is .gitmessage, and its comments carry the rules.\n" +
      "Run `bash scripts/setup-git.sh` if the template does not load.\n\n",
  );
  return 1;
}

// Run only when invoked as a script, so the tests can import the pure functions.
const entryPoint = process.argv[1];
if (entryPoint !== undefined && import.meta.url === pathToFileURL(entryPoint).href) {
  process.exit(main(process.argv));
}
