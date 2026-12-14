"use strict";

// Tests of scripts/validate-catalog.js. Each case builds a small git repository in a temporary
// folder (one package, a main branch, a committed catalog), edits index.json in its working
// tree and runs the validator on it, so no test touches this repository's history.
// Run: node --test tests/

const assert = require("node:assert/strict");
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const test = require("node:test");

const ROOT = path.resolve(__dirname, "..");
const VALIDATOR = path.join(ROOT, "scripts", "validate-catalog.js");

const made = [];

test.after(() => {
  for (const repo of made) fs.rmSync(repo, { recursive: true, force: true });
});

function git(repo, ...args) {
  const run = spawnSync(
    "git",
    ["-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", ...args],
    { encoding: "utf8" },
  );
  assert.equal(run.status, 0, `git ${args.join(" ")}: ${run.stderr}`);
  return run.stdout.trim();
}

function pyproject(version) {
  return `[project]\nname = "vth-data-demo"\nversion = "${version}"\n\n[tool.vth]\nkind = "source"\n`;
}

function catalogOf(lines, latest = "0.1.0") {
  lines = structuredClone(lines);
  return {
    schema: "vth.plugin.catalog.v1",
    plugins: [
      {
        name: "vth-data-demo",
        kind: "source",
        folder: "data/demo",
        title: "Demo source",
        latest,
        versions: lines,
      },
    ],
  };
}

function commitPackage(repo, version, message) {
  fs.mkdirSync(path.join(repo, "data", "demo"), { recursive: true });
  fs.writeFileSync(path.join(repo, "data", "demo", "pyproject.toml"), pyproject(version));
  git(repo, "add", "-A");
  git(repo, "commit", "-q", "-m", message);
  return git(repo, "rev-parse", "HEAD");
}

// A repository whose main holds package 0.1.0 and a committed catalog with that one line.
function fixture() {
  const repo = fs.mkdtempSync(path.join(process.env.TMPDIR || os.tmpdir(), "catalog-test-"));
  made.push(repo);
  git(repo, "init", "-q", "-b", "main");
  const first = commitPackage(repo, "0.1.0", "package 0.1.0");
  const lines = [{ version: "0.1.0", commit: first, yanked: false }];
  fs.writeFileSync(path.join(repo, "index.json"), JSON.stringify(catalogOf(lines)));
  git(repo, "add", "-A");
  git(repo, "commit", "-q", "-m", "catalog");
  return { repo, first, lines };
}

function write(repo, document) {
  const text = typeof document === "string" ? document : JSON.stringify(document, null, 2);
  fs.writeFileSync(path.join(repo, "index.json"), text);
}

function run(repo, ...extra) {
  const out = spawnSync(
    process.execPath,
    [VALIDATOR, path.join(repo, "index.json"), "--repo", repo, ...extra],
    { encoding: "utf8" },
  );
  return { code: out.status, out: out.stdout, err: out.stderr };
}

function expectInvalid(repo, pattern, ...extra) {
  const result = run(repo, ...extra);
  assert.equal(result.code, 1, `expected exit 1, got ${result.code}: ${result.out}${result.err}`);
  assert.match(result.err, pattern);
}

test("the real index.json of this repository is valid", () => {
  const out = spawnSync(process.execPath, [VALIDATOR, "index.json"], { cwd: ROOT, encoding: "utf8" });
  assert.equal(out.status, 0, out.stderr);
});

test("the committed catalog of a fixture is valid", () => {
  const { repo } = fixture();
  const result = run(repo);
  assert.equal(result.code, 0, result.err);
});

test("a new version at a later commit on main is accepted", () => {
  const { repo, lines } = fixture();
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(repo, catalogOf([...lines, { version: "0.2.0", commit: second, yanked: false }], "0.2.0"));
  assert.equal(run(repo).code, 0);
});

test("yanking an existing line is the one edit allowed", () => {
  const { repo, first } = fixture();
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(
    repo,
    catalogOf(
      [
        { version: "0.1.0", commit: first, yanked: true },
        { version: "0.2.0", commit: second, yanked: false },
      ],
      "0.2.0",
    ),
  );
  assert.equal(run(repo).code, 0);
});

test("editing the version of an existing line exits 1", () => {
  const { repo } = fixture();
  // The line now names 0.2.0 at a commit that holds 0.2.0, so only the immutability rule refuses it.
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(repo, catalogOf([{ version: "0.2.0", commit: second, yanked: false }], "0.2.0"));
  expectInvalid(repo, /0\.1\.0 was removed/);
});

test("editing the commit of an existing line exits 1", () => {
  const { repo, first } = fixture();
  // The new commit also holds 0.1.0 and is on main, so only the immutability rule can refuse it.
  fs.writeFileSync(path.join(repo, "data", "demo", "note.txt"), "x");
  git(repo, "add", "-A");
  git(repo, "commit", "-q", "-m", "touch");
  const moved = git(repo, "rev-parse", "HEAD");
  assert.notEqual(moved, first);
  write(repo, catalogOf([{ version: "0.1.0", commit: moved, yanked: false }]));
  expectInvalid(repo, /commit was edited .* never edited except yanked/);
});

test("removing an existing line exits 1", () => {
  const { repo } = fixture();
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(repo, catalogOf([{ version: "0.2.0", commit: second, yanked: false }], "0.2.0"));
  expectInvalid(repo, /0\.1\.0 was removed/);
});

test("setting latest to a yanked version exits 1", () => {
  const { repo, first } = fixture();
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(
    repo,
    catalogOf(
      [
        { version: "0.1.0", commit: first, yanked: false },
        { version: "0.2.0", commit: second, yanked: true },
      ],
      "0.2.0",
    ),
  );
  expectInvalid(repo, /latest 0\.2\.0 is yanked/);
});

test("latest below the highest release that is not yanked exits 1", () => {
  const { repo, first } = fixture();
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(
    repo,
    catalogOf(
      [
        { version: "0.1.0", commit: first, yanked: false },
        { version: "0.2.0", commit: second, yanked: false },
      ],
      "0.1.0",
    ),
  );
  expectInvalid(repo, /highest release that is not yanked is 0\.2\.0/);
});

test("a prerelease is never latest", () => {
  const { repo, first } = fixture();
  const second = commitPackage(repo, "0.2.0-rc.1", "package 0.2.0-rc.1");
  write(
    repo,
    catalogOf(
      [
        { version: "0.1.0", commit: first, yanked: false },
        { version: "0.2.0-rc.1", commit: second, yanked: false },
      ],
      "0.2.0-rc.1",
    ),
  );
  expectInvalid(repo, /highest release that is not yanked is 0\.1\.0/);
});

test("a commit whose pyproject has another version exits 1", () => {
  const { repo, first } = fixture();
  write(
    repo,
    catalogOf([
      { version: "0.1.0", commit: first, yanked: false },
      { version: "0.3.0", commit: first, yanked: false },
    ], "0.3.0"),
  );
  expectInvalid(repo, /two versions name the same commit|has version "0\.1\.0", not 0\.3\.0/);
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(
    repo,
    catalogOf([
      { version: "0.1.0", commit: first, yanked: false },
      { version: "0.3.0", commit: second, yanked: false },
    ], "0.3.0"),
  );
  expectInvalid(repo, /has version "0\.2\.0", not 0\.3\.0/);
});

test("a commit whose pyproject has another name exits 1", () => {
  const { repo, lines } = fixture();
  const document = catalogOf(lines);
  document.plugins[0].name = "vth-data-other";
  write(repo, document);
  expectInvalid(repo, /names "vth-data-demo", not vth-data-other/);
});

test("a commit that is not reachable from main exits 1", () => {
  const { repo, lines } = fixture();
  git(repo, "checkout", "-q", "-b", "side");
  const side = commitPackage(repo, "0.2.0", "package 0.2.0 on a side branch");
  git(repo, "checkout", "-q", "main");
  write(repo, catalogOf([...lines, { version: "0.2.0", commit: side, yanked: false }], "0.2.0"));
  expectInvalid(repo, /not reachable from main/);
});

test("a commit that does not exist exits 1", () => {
  const { repo, lines } = fixture();
  write(repo, catalogOf([...lines, { version: "0.2.0", commit: "a".repeat(40), yanked: false }], "0.2.0"));
  expectInvalid(repo, /does not exist in this repository/);
});

test("a folder that is not at that commit exits 1", () => {
  const { repo, lines } = fixture();
  const document = catalogOf(lines);
  document.plugins[0].folder = "data/missing";
  write(repo, document);
  expectInvalid(repo, /data\/missing\/pyproject\.toml does not exist/);
});

test("a kind whose folder is not in the repository exits 1", () => {
  const { repo, lines } = fixture();
  const document = catalogOf(lines);
  document.plugins[0].kind = "connector";
  document.plugins[0].folder = "broker/demo";
  write(repo, document);
  expectInvalid(repo, /broker\/demo\/pyproject\.toml does not exist/);
});

test("--base names the catalog an edit is compared with", () => {
  const { repo, first } = fixture();
  git(repo, "tag", "release-1");
  const second = commitPackage(repo, "0.2.0", "package 0.2.0");
  write(
    repo,
    catalogOf(
      [
        { version: "0.1.0", commit: first, yanked: false },
        { version: "0.2.0", commit: second, yanked: false },
      ],
      "0.2.0",
    ),
  );
  git(repo, "add", "-A");
  git(repo, "commit", "-q", "-m", "catalog 0.2.0");
  assert.equal(run(repo, "--base", "release-1").code, 0);
  expectInvalid(repo, /does not exist/, "--base", "no-such-ref");
});

test("malformed documents exit 1", () => {
  const { repo, lines } = fixture();
  const cases = [
    ["{", /not valid JSON/],
    [JSON.stringify({ ...catalogOf(lines), schema: "other" }), /schema must be/],
    [JSON.stringify({ ...catalogOf(lines), extra: 1 }), /unknown key extra/],
    ['{"schema":"vth.plugin.catalog.v1","plugins":[],"plugins":[]}', /repeats the key plugins/],
    [JSON.stringify({ ...catalogOf(lines), plugins: [catalogOf(lines).plugins[0], catalogOf(lines).plugins[0]] }), /repeats a name/],
  ];
  for (const [text, pattern] of cases) {
    write(repo, text);
    expectInvalid(repo, pattern);
  }
  const folder = catalogOf(lines);
  folder.plugins[0].versions[0].folder = "data/demo";
  write(repo, folder);
  expectInvalid(repo, /a Python version has a commit, not a folder/);
  const badKind = catalogOf(lines);
  badKind.plugins[0].kind = "js";
  write(repo, badKind);
  expectInvalid(repo, /kind must be one of source, execution, connector/);
  const badCommit = catalogOf(lines);
  badCommit.plugins[0].versions[0].commit = "ABC";
  write(repo, badCommit);
  expectInvalid(repo, /commit must be 40 lower-case hex/);
});

test("usage errors exit 2", () => {
  const out = spawnSync(process.execPath, [VALIDATOR, "--nope"], { encoding: "utf8" });
  assert.equal(out.status, 2);
  const ref = spawnSync(process.execPath, [VALIDATOR, "index.json", "--main", "--upload-pack=x"], { cwd: ROOT, encoding: "utf8" });
  assert.equal(ref.status, 2);
});
