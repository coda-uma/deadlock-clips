#!/usr/bin/env node
// SOULLOCK description + chapter generator.
// Reads compilation-plan.csv and writes a paste-ready YouTube description
// in SOULLOCK's own format: streamers inline, plain-English opt-out, editor's
// pick (optional `pick` column marked x), "STREAMER — moment" chapters,
// pinned-comment question, hashtags.
// Zero dependencies. Node 18+.
//
// Usage:
//   node tools/make_description.mjs
//   node tools/make_description.mjs --in compilation-plan.csv --out description.txt --title "Yoshi's Naughty List"

import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function parseArgs(argv) {
  const opts = {
    in: path.join(ROOT, 'compilation-plan.csv'),
    out: path.join(ROOT, 'description.txt'),
    title: '',
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--in' && argv[i + 1]) { opts.in = path.resolve(argv[++i]); }
    else if (a === '--out' && argv[i + 1]) { opts.out = path.resolve(argv[++i]); }
    else if (a === '--title' && argv[i + 1]) { opts.title = argv[++i]; }
    else if (!a.startsWith('--') && !opts._pos) { opts.in = path.resolve(a); opts._pos = true; }
  }
  return opts;
}

function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = '';
  let inQuotes = false;
  const clean = text.replace(/^\uFEFF/, '');
  const pushCell = () => { row.push(cell.trim()); cell = ''; };
  const pushRow = () => {
    if (row.some((c) => c !== '')) rows.push(row);
    row = [];
  };
  for (let i = 0; i < clean.length; i++) {
    const ch = clean[i];
    if (inQuotes) {
      if (ch === '"') {
        if (clean[i + 1] === '"') { cell += '"'; i++; } else { inQuotes = false; }
      } else {
        cell += ch;
      }
    } else if (ch === '"') {
      inQuotes = true;
    } else if (ch === ',') {
      pushCell();
    } else if (ch === '\n') {
      pushCell(); pushRow();
    } else if (ch === '\r') {
      // skip
    } else {
      cell += ch;
    }
  }
  if (cell !== '' || row.length) { pushCell(); pushRow(); }
  return rows;
}

function fmtTime(totalSeconds) {
  const s = Math.round(totalSeconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const two = (n) => String(n).padStart(2, '0');
  return h > 0 ? `${h}:${two(m)}:${two(sec)}` : `${m}:${two(sec)}`;
}

function main() {
  const opts = parseArgs(process.argv);
  if (!existsSync(opts.in)) {
    console.error(`Plan file not found: ${opts.in}\nCreate compilation-plan.csv with columns: streamer,moment,seconds,twitch_url`);
    process.exit(1);
  }

  const rows = parseCsv(readFileSync(opts.in, 'utf8'));
  if (rows.length < 2) {
    console.error('Plan file needs a header row + at least one clip row.');
    process.exit(1);
  }

  const header = rows[0].map((h) => h.toLowerCase());
  const idx = {
    streamer: header.indexOf('streamer'),
    moment: header.indexOf('moment'),
    seconds: header.indexOf('seconds'),
    url: header.indexOf('twitch_url'),
    pick: header.indexOf('pick'),
  };
  const missing = ['streamer', 'moment', 'seconds'].filter((k) => idx[k] === -1);
  if (missing.length) {
    console.error(`Plan header missing column(s): ${missing.join(', ')}. Expected: streamer,moment,seconds,twitch_url`);
    process.exit(1);
  }

  const clips = [];
  const errors = [];
  rows.slice(1).forEach((r, i) => {
    const line = i + 2;
    const streamer = (r[idx.streamer] || '').replace(/^@/, '').trim();
    const moment = (r[idx.moment] || '').trim();
    const secondsRaw = (r[idx.seconds] || '').trim();
    const url = idx.url >= 0 ? (r[idx.url] || '').trim() : '';
    const pick = idx.pick >= 0 && /^x$/i.test((r[idx.pick] || '').trim());
    if (!streamer || !moment) {
      errors.push(`line ${line}: streamer and moment are required`);
      return;
    }
    const seconds = Number(secondsRaw);
    if (!Number.isFinite(seconds) || seconds <= 0) {
      errors.push(`line ${line}: seconds must be a positive number`);
      return;
    }
    clips.push({ streamer, moment, seconds, url, pick });
  });

  if (errors.length) {
    console.error('Fix these rows first:\n' + errors.join('\n'));
    process.exit(1);
  }
  if (clips.length === 0) {
    console.error('No clip rows found in the plan.');
    process.exit(1);
  }

  const warnings = [];
  if (clips.length < 3) warnings.push('Fewer than 3 chapters — YouTube will not show chapters.');
  let cursor = 0;
  const chapterLines = [];
  const streamers = [];
  const seen = new Set();
  let pick = null;

  for (const c of clips) {
    const login = c.streamer.toLowerCase();
    const display = c.streamer;
    const url = c.url || `https://www.twitch.tv/${login}`;
    if (!seen.has(login)) {
      seen.add(login);
      streamers.push(`${display} — ${url}`);
    }
    chapterLines.push(`${fmtTime(cursor)} ${display} — ${c.moment}`);
    if (c.pick && !pick) pick = `${display} — ${c.moment}`;
    if (c.seconds < 10) warnings.push(`clip at ${fmtTime(cursor)} is under 10s — YouTube chapters require 10s minimum each.`);
    cursor += c.seconds;
  }
  if (cursor < 60) warnings.push(`total runtime is ${cursor}s — YouTube chapters need a 60s+ video.`);

  const lines = [];
  if (opts.title) {
    lines.push(opts.title, '');
  }
  lines.push('streamers in this one:');
  lines.push(...streamers);
  lines.push('');
  lines.push("Your clip's in here and you want it out? Comment — it's gone, no questions.");
  lines.push('');
  if (pick) {
    lines.push(`EDITOR'S PICK → ${pick}`);
    lines.push('');
  }
  lines.push(...chapterLines);
  lines.push('');
  lines.push('Which clip broke you? Tell me below.');
  lines.push('');
  lines.push('#deadlock #deadlockclips #deadlockhighlights');

  const out = lines.join('\n') + '\n';
  writeFileSync(opts.out, out, 'utf8');

  console.log(`Clips: ${clips.length} | Streamers: ${streamers.length} | Runtime: ${fmtTime(cursor)}`);
  console.log(`Saved -> ${opts.out}\n`);
  console.log(out);
  if (warnings.length) console.warn('Warnings:\n- ' + warnings.join('\n- '));
}

main();
