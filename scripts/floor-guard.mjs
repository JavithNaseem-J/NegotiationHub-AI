#!/usr/bin/env node
// floor-guard.mjs — diff-scoped enforcement of the CONSTRAINTS.md floor.
// Usage: node scripts/floor-guard.mjs [--base <ref>] (default base: main)
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';

const base = (() => {
  const i = process.argv.indexOf('--base');
  return i > -1 && process.argv[i + 1] ? process.argv[i + 1] : 'main';
})();

const git = (args, { diffExit = false } = {}) => {
  try {
    return execFileSync('git', args, {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'pipe'],
      maxBuffer: 16 * 1024 * 1024,
    });
  } catch (e) {
    return diffExit && e.status === 1 && typeof e.stdout === 'string' ? e.stdout : null;
  }
};
const bail = (msg) => {
  console.error('floor-guard: ' + msg);
  process.exit(2);
};

const top = git(['rev-parse', '--show-toplevel'])?.trim();
if (!top) bail('not inside a git work tree');
process.chdir(top);

const mergeBase = git(['merge-base', base, 'HEAD'])?.trim();
if (!mergeBase) bail('no merge base against ' + base);

const tracked = git(['diff', '--unified=0', mergeBase, '--']);
if (tracked === null) bail('could not diff against ' + mergeBase);

const untrackedRaw = git(['ls-files', '--others', '--exclude-standard']);
if (untrackedRaw === null) bail('could not list untracked files');

const added = [];
const removed = [];
const deleted = [];
const pathOf = (s) => s.replace(/^[ab]\//, '').replace(/\t$/, '');

const parseUnifiedDiff = (diffText) => {
  let file = '';
  let oldFile = '';
  let inHeader = false;
  let oldLine = 0;
  let newLine = 0;

  for (const line of diffText.split(/\r?\n/)) {
    if (line.startsWith('diff ')) inHeader = true;
    else if (line.startsWith('@@')) {
      inHeader = false;
      const m = /^@@ -(\d+)(?:,\d+)? \+(\d+)/.exec(line);
      if (m) {
        oldLine = Number(m[1]);
        newLine = Number(m[2]);
      }
    } else if (inHeader) {
      if (line.startsWith('--- ')) oldFile = pathOf(line.slice(4));
      else if (line.startsWith('+++ ')) {
        const newFile = pathOf(line.slice(4));
        file = newFile === '/dev/null' || newFile === 'NUL' ? oldFile : newFile;
        if (newFile === '/dev/null' || newFile === 'NUL') deleted.push(file);
      }
    } else if (line.startsWith('+')) {
      added.push({ file, line: newLine++, text: line.slice(1) });
    } else if (line.startsWith('-')) {
      removed.push({ file, oldPath: oldFile, line: oldLine++, text: line.slice(1) });
    } else if (line.startsWith(' ')) {
      oldLine++;
      newLine++;
    }
  }
};

parseUnifiedDiff(tracked);

// Untracked text files: inspect added lines directly so Windows path handling never fails.
for (const relPath of untrackedRaw.split(/\r?\n/).filter(Boolean)) {
  try {
    const content = fs.readFileSync(relPath, 'utf8');
    content.split(/\r?\n/).forEach((lineText, idx) => {
      added.push({ file: relPath, line: idx + 1, text: lineText });
    });
  } catch {
    bail('could not read untracked file ' + relPath);
  }
}

const findings = [];
const flag = (rule, where) => findings.push({ rule, where });
const at = (l) => `${l.file}:${l.line}`;
const atBase = (l) => `${l.oldPath}:${l.line} (removed)`;
const isTest = (f) => /\.(test|spec)\.|_test\.|test_/.test(f);
const isConstraints = (f) => /CONSTRAINTS\.md$/.test(f);
const isSelfGuard = (f) => f === 'scripts/floor-guard.mjs';
const isDoc = (f) => /\.md$/i.test(f);

const SUPPRESSIONS =
  /@ts-ignore|@ts-nocheck|eslint-disable|biome-ignore|#\s*noqa|#\s*type:\s*ignore|istanbul ignore|nosemgrep|gitleaks:allow|Stryker disable/;
const STUBS =
  /throw new (?:Error|NotImplemented).*[Nn]ot implemented|raise NotImplementedError|catch\s*\(\w*\)\s*\{\s*\}|catch\s*\{\s*\}|\bTODO\b|pass\s*#\s*stub/;
const SKIPS =
  /\.(?:skip|todo)\b|\bxit\(|\bxdescribe\(|@pytest\.mark\.skip|t\.Skip\(/;
const SECRET_LIKE =
  /(?:csk-|sk-[A-Za-z0-9]{16,}|postgres(?:ql)?:\/\/[^:\s]+:[^@\s]{4,}@)/;

for (const l of added) {
  const { file, text } = l;
  if (isSelfGuard(file)) continue;
  if (!isDoc(file)) {
    if (SUPPRESSIONS.test(text)) flag('silenced-checker', at(l));
    if (STUBS.test(text)) flag('unfinished-work', at(l));
    if (SKIPS.test(text)) flag('test-made-easier', at(l));
    if (SECRET_LIKE.test(text)) flag('secret-like-literal', at(l));
  }
  if (isConstraints(file) && /^\| *(W|E)\d+ *\|/.test(text)) {
    flag('new-exception', at(l));
  }
}

for (const f of deleted) {
  if (isTest(f)) flag('test-deleted', `${f} (file deleted)`);
}
for (const l of removed) {
  if (isTest(l.file) && !deleted.includes(l.file) && /\b(expect|assert|should)\b/.test(l.text)) {
    flag('assertion-removed', atBase(l));
  }
}

const ruleKey = (t) => {
  const s = t.trim();
  if (s.startsWith('|')) {
    return s.split('|').map((c) => c.trim()).filter(Boolean)[0] ?? '';
  }
  if (/^[-*] /.test(s)) return s.slice(2).split(':')[0].trim();
  return null;
};
const isException = (t) => /^\| *(W|E)\d+ *\|/.test(t.trim());
const MIN_BEFORE = /(>=|>|≥|at least|minimum|\bmin\b|no less than|not fall|not drop)\s*$/;
const MAX_BEFORE = /(<=|<|≤|at most|maximum|\bmax\b|no more than|under|below|not grow|not exceed)\s*$/;
const MIN_AFTER = /^\s*\S*\s*(?:\|\s*)?(or more|or higher|must not fall|must not drop)/;
const MAX_AFTER = /^\s*\S*\s*(?:\|\s*)?(or less|or lower|must not grow|must not exceed)/;
const thresholds = (t) => {
  const out = [];
  const re = /\d+(?:\.\d+)?/g;
  let m;
  while ((m = re.exec(t))) {
    const before = t.slice(Math.max(0, m.index - 24), m.index).toLowerCase();
    const after = t.slice(m.index + m[0].length, m.index + m[0].length + 40).toLowerCase();
    const dir =
      MIN_BEFORE.test(before) || MIN_AFTER.test(after)
        ? 'min'
        : MAX_BEFORE.test(before) || MAX_AFTER.test(after)
          ? 'max'
          : null;
    out.push({ n: Number(m[0]), dir });
  }
  return out;
};

const removedRules = removed.filter((l) => isConstraints(l.file) && ruleKey(l.text) !== null);
const addedRules = added.filter((l) => isConstraints(l.file) && ruleKey(l.text) !== null);
for (const r of removedRules) {
  const a = addedRules.find((x) => ruleKey(x.text) === ruleKey(r.text));
  if (!a) {
    if (!isException(r.text)) flag('rule-removed', atBase(r));
    continue;
  }
  const before = thresholds(r.text);
  const after = thresholds(a.text);
  let verdict = null;
  for (const dir of ['min', 'max', null]) {
    const was = before.filter((x) => x.dir === dir);
    const now = after.filter((x) => x.dir === dir);
    was.forEach((b, i) => {
      const n = now[i];
      if (verdict) return;
      if (!n) verdict = 'threshold-removed';
      else if (n.n === b.n) return;
      else if (dir === 'min' ? n.n < b.n : dir === 'max' ? n.n > b.n : true) {
        verdict = dir ? 'threshold-loosened' : 'threshold-changed';
      }
    });
  }
  if (verdict) flag(verdict, `${atBase(r)} -> ${at(a)}`);
}

if (findings.length === 0) {
  console.log('floor-guard: clean');
  process.exit(0);
}
console.error('floor-guard: ' + findings.length + ' floor violation(s):');
for (const f of findings) console.error(`  [${f.rule}] ${f.where}`);
process.exit(1);
