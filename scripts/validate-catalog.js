#!/usr/bin/env node
"use strict";

// Validates index.json, the Python package catalog of this repository (schema
// vth.plugin.catalog.v1, Spec 41 section 15), the way the core's parse_catalog reads it, and
// checks what only a git history can show:
//
//   * at each version's commit the package folder's pyproject.toml has that name and version;
//   * every commit is reachable from main;
//   * an existing line is never edited except `yanked`, and never removed (compared with the
//     catalog at the base ref);
//   * latest is the highest version that is neither a prerelease nor yanked.
//
// Usage: node scripts/validate-catalog.js [index.json] [--repo DIR] [--main REF] [--base REF]
//
//   --repo  the git repository to read (default: the current directory)
//   --main  the ref every commit must be reachable from (default: origin/main, else main)
//   --base  the ref holding the catalog to compare with (default: the --main ref); a ref that
//           does not exist is an error when given and a skipped check when defaulted
//
// It runs `git` (read-only: cat-file, show, merge-base, rev-parse) and nothing else: no network,
// no shell, no file written. Exit 0 when the catalog is valid, 1 when it is not, 2 on a usage
// error.

const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const SCHEMA = "vth.plugin.catalog.v1";
const KINDS = ["source", "execution", "connector"];
const FOLDER_OF_KIND = { source: "data", execution: "execution", connector: "broker" };
const NAME = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const FOLDER = /^(data|execution|broker)\/[a-z0-9][a-z0-9-]*$/;
const VERSION = /^(\d{1,9})\.(\d{1,9})\.(\d{1,9})(?:-([0-9A-Za-z.-]{1,32}))?$/;
const COMMIT = /^[0-9a-f]{40}$/;
const REF = /^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}$/;
const MAX_BYTES = 1_000_000;
const MAX_PLUGINS = 200;
const MAX_VERSIONS = 200;

class Invalid extends Error {}

function fail(message) {
  throw new Invalid(message);
}

// ---------------------------------------------------------------------------------------------
// JSON with duplicate keys refused (JSON.parse keeps the last one silently).

function parseStrictJson(text) {
  let pos = 0;

  const skip = () => {
    while (pos < text.length && " \t\n\r".includes(text[pos])) pos += 1;
  };

  const string = () => {
    const start = pos;
    pos += 1;
    while (pos < text.length && text[pos] !== '"') pos += text[pos] === "\\" ? 2 : 1;
    pos += 1;
    return JSON.parse(text.slice(start, pos));
  };

  const value = () => {
    skip();
    const ch = text[pos];
    if (ch === "{") {
      pos += 1;
      const out = {};
      skip();
      if (text[pos] === "}") {
        pos += 1;
        return out;
      }
      for (;;) {
        skip();
        if (text[pos] !== '"') fail(`is not valid JSON (expected a key at offset ${pos}).`);
        const key = string();
        if (Object.prototype.hasOwnProperty.call(out, key)) fail(`repeats the key ${key}.`);
        skip();
        if (text[pos] !== ":") fail(`is not valid JSON (expected ':' at offset ${pos}).`);
        pos += 1;
        out[key] = value();
        skip();
        if (text[pos] === ",") {
          pos += 1;
          continue;
        }
        if (text[pos] === "}") {
          pos += 1;
          return out;
        }
        fail(`is not valid JSON (expected ',' or '}' at offset ${pos}).`);
      }
    }
    if (ch === "[") {
      pos += 1;
      const out = [];
      skip();
      if (text[pos] === "]") {
        pos += 1;
        return out;
      }
      for (;;) {
        out.push(value());
        skip();
        if (text[pos] === ",") {
          pos += 1;
          continue;
        }
        if (text[pos] === "]") {
          pos += 1;
          return out;
        }
        fail(`is not valid JSON (expected ',' or ']' at offset ${pos}).`);
      }
    }
    if (ch === '"') return string();
    const match = /^(?:true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(text.slice(pos));
    if (match === null) fail(`is not valid JSON (unexpected text at offset ${pos}).`);
    pos += match[0].length;
    return JSON.parse(match[0]);
  };

  const result = value();
  skip();
  if (pos !== text.length) fail(`is not valid JSON (text after the document at offset ${pos}).`);
  return result;
}

// ---------------------------------------------------------------------------------------------
// Versions

function versionKey(version) {
  const m = VERSION.exec(version);
  if (m === null) fail(`${JSON.stringify(version)} is not a version (major.minor.patch[-pre]).`);
  return { nums: [Number(m[1]), Number(m[2]), Number(m[3])], pre: m[4] === undefined ? null : m[4] };
}

function comparePre(a, b) {
  const left = a.split(".");
  const right = b.split(".");
  for (let i = 0; i < Math.max(left.length, right.length); i += 1) {
    if (left[i] === undefined) return -1;
    if (right[i] === undefined) return 1;
    const ln = /^\d+$/.test(left[i]);
    const rn = /^\d+$/.test(right[i]);
    if (ln && rn) {
      const diff = Number(left[i]) - Number(right[i]);
      if (diff !== 0) return diff < 0 ? -1 : 1;
    } else if (ln !== rn) {
      return ln ? -1 : 1;
    } else if (left[i] !== right[i]) {
      return left[i] < right[i] ? -1 : 1;
    }
  }
  return 0;
}

function compareVersions(a, b) {
  const ka = versionKey(a);
  const kb = versionKey(b);
  for (let i = 0; i < 3; i += 1) {
    if (ka.nums[i] !== kb.nums[i]) return ka.nums[i] < kb.nums[i] ? -1 : 1;
  }
  if (ka.pre === null && kb.pre === null) return 0;
  if (ka.pre === null) return 1;
  if (kb.pre === null) return -1;
  return comparePre(ka.pre, kb.pre);
}

// ---------------------------------------------------------------------------------------------
// The document

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function checkObject(value, where, known, required) {
  if (!isObject(value)) fail(`${where} must be a JSON object.`);
  const extra = Object.keys(value).filter((key) => !known.includes(key)).sort();
  if (extra.length > 0) {
    fail(`${where} has unknown key ${extra.join(", ")}; known: ${[...known].sort().join(", ")}.`);
  }
  const missing = required.filter((key) => !(key in value));
  if (missing.length > 0) fail(`${where} is missing ${missing.join(", ")}.`);
  return value;
}

function checkTitle(where, title) {
  // One line of 1 to 80 characters, no control characters.
  if (
    typeof title !== "string" ||
    title.trim() === "" ||
    title.length > 80 ||
    /[\u0000-\u001f\u007f]/.test(title)
  ) {
    fail(`${where}: title must be one line of 1 to 80 characters.`);
  }
}

function checkLatest(name, latest, versions) {
  const where = `plugin ${name}`;
  const current = versions.find((v) => v.version === latest);
  if (current === undefined) fail(`${where}: latest ${latest} is not one of its versions.`);
  if (current.yanked === true) {
    fail(`${where}: latest ${latest} is yanked; a yanked version is never latest.`);
  }
  const releases = versions.filter((v) => v.yanked !== true && versionKey(v.version).pre === null);
  if (releases.length === 0) {
    fail(`${where}: no version is a release that is not yanked, so there is no latest.`);
  }
  const highest = releases.reduce((a, b) => (compareVersions(b.version, a.version) > 0 ? b : a));
  if (highest.version !== latest) {
    fail(
      `${where}: latest is ${latest}, but the highest release that is not yanked is ` +
        `${highest.version}; latest is computed, not chosen.`,
    );
  }
}

// The shape of the catalog: what the core's parse_catalog(family="python") refuses.
function checkShape(text) {
  if (Buffer.byteLength(text, "utf8") > MAX_BYTES) fail(`is larger than ${MAX_BYTES} bytes.`);
  const document = parseStrictJson(text);
  const top = checkObject(document, "the catalog", ["schema", "plugins"], ["schema", "plugins"]);
  if (top.schema !== SCHEMA) {
    fail(`schema must be ${JSON.stringify(SCHEMA)}; found ${JSON.stringify(top.schema)}.`);
  }
  if (!Array.isArray(top.plugins) || top.plugins.length > MAX_PLUGINS) {
    fail(`plugins must be a list of at most ${MAX_PLUGINS} entries.`);
  }
  const keys = ["name", "title", "kind", "folder", "latest", "versions"];
  const seen = new Set();
  for (const [index, raw] of top.plugins.entries()) {
    const entry = checkObject(raw, `plugins[${index}]`, keys, keys);
    const { name, kind, folder } = entry;
    if (typeof name !== "string" || !NAME.test(name) || name.length > 64) {
      fail(
        `plugins[${index}]: name must be lower-case letters, digits and hyphens, at most 64 ` +
          "characters.",
      );
    }
    if (seen.has(name)) fail("plugins repeats a name.");
    seen.add(name);
    if (!KINDS.includes(kind)) {
      fail(`plugin ${name}: kind must be one of ${KINDS.join(", ")}; found ${JSON.stringify(kind)}.`);
    }
    if (
      typeof folder !== "string" ||
      !FOLDER.test(folder) ||
      !folder.startsWith(`${FOLDER_OF_KIND[kind]}/`)
    ) {
      fail(
        `plugin ${name}: folder must look like ${FOLDER_OF_KIND[kind]}/<name> for a ${kind} ` +
          `package; found ${JSON.stringify(folder)}.`,
      );
    }
    checkTitle(`plugin ${name}`, entry.title);
    if (typeof entry.latest !== "string" || !VERSION.test(entry.latest)) {
      fail(`plugin ${name}: latest ${JSON.stringify(entry.latest)} must look like 1.0.0.`);
    }
    if (
      !Array.isArray(entry.versions) ||
      entry.versions.length === 0 ||
      entry.versions.length > MAX_VERSIONS
    ) {
      fail(`plugin ${name}: versions must be a list of 1 to ${MAX_VERSIONS} entries.`);
    }
    const numbers = new Set();
    const commits = new Set();
    for (const [position, line] of entry.versions.entries()) {
      const at = `plugin ${name}, versions[${position}]`;
      if (isObject(line) && "folder" in line) {
        fail(
          `${at}: a Python version has a commit, not a folder; the package's folder is a field ` +
            "of the plugin.",
        );
      }
      checkObject(line, at, ["version", "commit", "yanked"], ["version", "commit"]);
      if (typeof line.version !== "string" || !VERSION.test(line.version)) {
        fail(`${at}: version ${JSON.stringify(line.version)} must look like 1.0.0 or 1.0.0-rc.1.`);
      }
      if (typeof line.commit !== "string" || !COMMIT.test(line.commit)) {
        fail(`${at}: commit must be 40 lower-case hex characters; found ${JSON.stringify(line.commit)}.`);
      }
      if ("yanked" in line && typeof line.yanked !== "boolean") {
        fail(`${at}: yanked must be true or false.`);
      }
      if (numbers.has(line.version)) fail(`plugin ${name}: versions repeats a version.`);
      if (commits.has(line.commit)) fail(`plugin ${name}: two versions name the same commit.`);
      numbers.add(line.version);
      commits.add(line.commit);
    }
    checkLatest(name, entry.latest, entry.versions);
  }
  return top;
}

// ---------------------------------------------------------------------------------------------
// git (read only; arguments go as an array, never through a shell)

function git(repo, args) {
  const run = spawnSync("git", ["-C", repo, ...args], {
    encoding: "utf8",
    maxBuffer: 16 * 1024 * 1024,
    env: { ...process.env, GIT_TERMINAL_PROMPT: "0", GIT_OPTIONAL_LOCKS: "0" },
  });
  if (run.error) fail(`cannot run git: ${run.error.message}`);
  return { ok: run.status === 0, status: run.status, out: run.stdout, err: run.stderr };
}

function refExists(repo, ref) {
  return git(repo, ["rev-parse", "--verify", "--quiet", `${ref}^{commit}`]).ok;
}

// The [project] table of a pyproject.toml: just name and version, which are plain strings.
function projectOf(text) {
  const found = {};
  let inProject = false;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const table = /^\[([^\]]+)\]\s*(?:#.*)?$/.exec(line);
    if (table !== null) {
      inProject = table[1].trim() === "project";
      continue;
    }
    if (!inProject) continue;
    const key = /^(name|version)\s*=\s*"([^"]*)"\s*(?:#.*)?$/.exec(line);
    if (key !== null) found[key[1]] = key[2];
  }
  return found;
}

function toolVthKind(text) {
  let inTable = false;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const table = /^\[([^\]]+)\]\s*(?:#.*)?$/.exec(line);
    if (table !== null) {
      inTable = table[1].trim() === "tool.vth";
      continue;
    }
    if (!inTable) continue;
    const key = /^kind\s*=\s*"([^"]*)"/.exec(line);
    if (key !== null) return key[1];
  }
  return null;
}

function checkAgainstGit(catalog, repo, mainRef) {
  for (const entry of catalog.plugins) {
    for (const line of entry.versions) {
      const where = `plugin ${entry.name} ${line.version}`;
      if (!git(repo, ["cat-file", "-e", `${line.commit}^{commit}`]).ok) {
        fail(`${where}: the commit ${line.commit} does not exist in this repository.`);
      }
      const reachable = git(repo, ["merge-base", "--is-ancestor", line.commit, mainRef]);
      if (reachable.status === 1) {
        fail(`${where}: the commit ${line.commit} is not reachable from ${mainRef}.`);
      }
      if (!reachable.ok) fail(`${where}: cannot compare ${line.commit} with ${mainRef}.`);
      const shown = git(repo, ["show", `${line.commit}:${entry.folder}/pyproject.toml`]);
      if (!shown.ok) {
        fail(`${where}: ${entry.folder}/pyproject.toml does not exist at ${line.commit}.`);
      }
      const project = projectOf(shown.out);
      if (project.name !== entry.name) {
        fail(
          `${where}: ${entry.folder}/pyproject.toml at ${line.commit} names ` +
            `${JSON.stringify(project.name)}, not ${entry.name}.`,
        );
      }
      if (project.version !== line.version) {
        fail(
          `${where}: ${entry.folder}/pyproject.toml at ${line.commit} has version ` +
            `${JSON.stringify(project.version)}, not ${line.version}.`,
        );
      }
      const kind = toolVthKind(shown.out);
      if (kind !== entry.kind) {
        fail(
          `${where}: [tool.vth] kind at ${line.commit} is ${JSON.stringify(kind)}, ` +
            `not ${entry.kind}.`,
        );
      }
    }
  }
}

// An existing line is never edited except `yanked`, and never removed.
function checkAgainstBase(catalog, baseCatalog) {
  for (const old of baseCatalog.plugins) {
    const entry = catalog.plugins.find((p) => p.name === old.name);
    if (entry === undefined) fail(`plugin ${old.name} was removed; a package is yanked, never deleted.`);
    for (const field of ["kind", "folder"]) {
      if (entry[field] !== old[field]) {
        fail(`plugin ${old.name}: ${field} was edited (${old[field]} -> ${entry[field]}); an existing entry is never edited.`);
      }
    }
    for (const oldLine of old.versions) {
      const line = entry.versions.find((v) => v.version === oldLine.version);
      if (line === undefined) {
        fail(`plugin ${old.name} ${oldLine.version} was removed; a version is yanked, never deleted.`);
      }
      if (line.commit !== oldLine.commit) {
        fail(
          `plugin ${old.name} ${oldLine.version}: commit was edited (${oldLine.commit} -> ` +
            `${line.commit}); an existing line is never edited except yanked.`,
        );
      }
    }
  }
}

// ---------------------------------------------------------------------------------------------

function usage(message) {
  process.stderr.write(
    `${message}\nusage: node scripts/validate-catalog.js [index.json] [--repo DIR] [--main REF] [--base REF]\n`,
  );
  process.exit(2);
}

function parseArgs(argv) {
  const options = { file: "index.json", repo: ".", main: null, base: null };
  const positional = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === "--repo" || arg === "--main" || arg === "--base") {
      i += 1;
      if (argv[i] === undefined) usage(`${arg} needs a value.`);
      options[arg.slice(2)] = argv[i];
    } else if (arg.startsWith("-")) {
      usage(`unknown option ${arg}.`);
    } else {
      positional.push(arg);
    }
  }
  if (positional.length > 1) usage("only one catalog file can be checked.");
  if (positional.length === 1) options.file = positional[0];
  // GitHub gives an all-zero "before" commit on the first push of a branch: nothing to compare.
  if (options.base !== null && /^0{40}$/.test(options.base)) options.base = null;
  for (const ref of [options.main, options.base]) {
    if (ref !== null && !REF.test(ref)) usage(`${JSON.stringify(ref)} is not a git ref name.`);
  }
  return options;
}

function main(argv) {
  const options = parseArgs(argv);
  const notes = [];
  try {
    let text;
    try {
      text = fs.readFileSync(options.file, "utf8");
    } catch (error) {
      fail(`cannot read ${options.file}: ${error.code ?? error.message}.`);
    }
    const catalog = checkShape(text);

    const repo = path.resolve(options.repo);
    if (!git(repo, ["rev-parse", "--git-dir"]).ok) fail(`${repo} is not a git repository.`);

    let mainRef = options.main;
    if (mainRef === null) {
      mainRef = ["origin/main", "main"].find((ref) => refExists(repo, ref)) ?? null;
      if (mainRef === null) fail("neither origin/main nor main exists; fetch main first.");
    } else if (!refExists(repo, mainRef)) {
      fail(`the ref ${mainRef} does not exist.`);
    }
    checkAgainstGit(catalog, repo, mainRef);

    const baseRef = options.base ?? mainRef;
    if (options.base !== null && !refExists(repo, baseRef)) fail(`the ref ${baseRef} does not exist.`);
    const inRepo = path.relative(repo, path.resolve(options.file)).split(path.sep).join("/");
    if (inRepo.startsWith("..")) fail(`${options.file} is not inside ${repo}.`);
    const previous = git(repo, ["show", `${baseRef}:${inRepo}`]);
    if (previous.ok) {
      let baseCatalog;
      try {
        baseCatalog = checkShape(previous.out);
      } catch (error) {
        if (!(error instanceof Invalid)) throw error;
        fail(`the catalog at ${baseRef} is not valid (${error.message})`);
      }
      checkAgainstBase(catalog, baseCatalog);
    } else {
      notes.push(`no catalog at ${baseRef}: first release, nothing to compare with.`);
    }

    const count = catalog.plugins.reduce((sum, p) => sum + p.versions.length, 0);
    for (const note of notes) process.stdout.write(`note: ${note}\n`);
    process.stdout.write(
      `ok: ${options.file}: ${catalog.plugins.length} packages, ${count} versions, ` +
        `commits reachable from ${mainRef}.\n`,
    );
    return 0;
  } catch (error) {
    if (!(error instanceof Invalid)) throw error;
    process.stderr.write(`error: ${options.file}: ${error.message}\n`);
    return 1;
  }
}

if (require.main === module) {
  process.exit(main(process.argv.slice(2)));
}

module.exports = { checkShape, compareVersions, projectOf };
