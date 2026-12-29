#!/usr/bin/env node
// Build a Premiere-ready edit package from a compilation plan.
//
// Reads a plan CSV (streamer,moment,seconds,twitch_url,clip_url), then:
//   1. Downloads each Twitch clip with yt-dlp.
//   2. Transcodes it to edit-friendly uniform media:
//      1920x1080, 60fps CFR, H.264 (yuv420p), AAC 48kHz stereo, loudness-normalized.
//   3. Probes durations -> edit/manifest.json.
//   4. Splices the normalized clips in plan order into a rough-cut preview.
//   5. Writes an FCP7 XML timeline (xmeml) that Premiere Pro imports as an editable sequence.
//
// Usage:
//   node tools/prepare_edit.mjs
//   node tools/prepare_edit.mjs --plan dls-plan.csv --out edit-dls --name "SOULLOCK DLS 01"
//   node tools/prepare_edit.mjs --force        (re-download and re-encode everything)
//
// Requirements: Node 18+, yt-dlp, ffmpeg, ffprobe on PATH.

import { spawnSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import {
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const FPS = 60;
const WIDTH = 1920;
const HEIGHT = 1080;

function parseArgs(argv) {
  const opts = {
    plan: path.join(ROOT, 'compilation-plan.csv'),
    out: path.join(ROOT, 'edit'),
    name: 'SOULLOCK Comp 1',
    force: false,
  };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--plan' && argv[i + 1]) opts.plan = path.resolve(argv[++i]);
    else if (a === '--out' && argv[i + 1]) opts.out = path.resolve(argv[++i]);
    else if (a === '--name' && argv[i + 1]) opts.name = argv[++i];
    else if (a === '--force') opts.force = true;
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
  const pushRow = () => { if (row.some((c) => c !== '')) rows.push(row); row = []; };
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

function run(cmd, args, timeout = 120000) {
  const res = spawnSync(cmd, args, {
    encoding: 'utf8',
    timeout,
    windowsHide: true,
    maxBuffer: 64 * 1024 * 1024,
  });
  if (res.error) {
    throw new Error(`${cmd} could not run (${res.error.code || res.error.name})`);
  }
  if (res.status !== 0) {
    const tail = (res.stderr || res.stdout || '').trim().split(/\r?\n/).slice(-2).join(' | ').slice(0, 300);
    throw new Error(`${cmd} exited ${res.status}: ${tail}`);
  }
  return (res.stdout || '').trim();
}

function probeVideo(file) {
  const out = run('ffprobe', [
    '-v', 'error', '-select_streams', 'v:0',
    '-show_entries', 'stream=nb_frames,duration',
    '-of', 'json', file,
  ], 30000);
  let parsed;
  try {
    parsed = JSON.parse(out);
  } catch {
    throw new Error('probe output unreadable');
  }
  const stream = Array.isArray(parsed.streams) ? parsed.streams[0] : null;
  if (!stream) throw new Error('no video stream');
  let frames = Number(stream.nb_frames);
  if (!Number.isFinite(frames) || frames <= 0) {
    const dur = Number(stream.duration);
    if (!Number.isFinite(dur) || dur <= 0) throw new Error('could not read frame count');
    frames = Math.round(dur * FPS);
  }
  frames = Math.max(1, Math.round(frames));
  return { frames, duration: frames / FPS };
}

// Premiere-style FCP7 XML file URL for Windows: file://localhost/C%3a/dir/file.mp4
function toPathUrl(absPath) {
  const segments = absPath.replace(/\\/g, '/').split('/');
  const encoded = segments
    .map((seg, i) => (i === 0 ? encodeURIComponent(seg).replace('%3A', '%3a') : encodeURIComponent(seg)))
    .join('/');
  return `file://localhost/${encoded}`;
}

function slug(text, maxLen = 28) {
  return String(text)
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, maxLen) || 'clip';
}

function xmlEsc(value) {
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&apos;');
}

function buildPremiereXml(entries, seqName) {
  const rate = `<rate><timebase>${FPS}</timebase><ntsc>FALSE</ntsc></rate>`;
  const totalFrames = entries.reduce((acc, e) => acc + e.frames, 0);

  const videoItems = [];
  const audioTrack1 = [];
  const audioTrack2 = [];
  let cursor = 0;

  for (const e of entries) {
    const n = e.index;
    const start = cursor;
    const end = start + e.frames;
    cursor = end;

    const pathurl = xmlEsc(toPathUrl(e.path));
    const fileName = xmlEsc(e.file);

    const links =
      `            <link><linkclipref>clipitem-${n}</linkclipref><mediatype>video</mediatype><trackindex>1</trackindex><clipindex>1</clipindex></link>\n` +
      `            <link><linkclipref>clipitem-${n}-1</linkclipref><mediatype>audio</mediatype><trackindex>1</trackindex><clipindex>1</clipindex><groupindex>1</groupindex></link>\n` +
      `            <link><linkclipref>clipitem-${n}-2</linkclipref><mediatype>audio</mediatype><trackindex>2</trackindex><clipindex>1</clipindex><groupindex>1</groupindex></link>`;

    const logging =
      `            <logginginfo>\n` +
      `              <description>${xmlEsc(e.moment)}</description>\n` +
      `              <scene/>\n              <shottake/>\n              <lognote/>\n              <good/>\n` +
      `              <originalvideofilename/>\n              <originalaudiofilename/>\n` +
      `            </logginginfo>`;

    videoItems.push(
`        <clipitem id="clipitem-${n}">
          <masterclipid>masterclip-${n}</masterclipid>
          <name>${fileName}</name>
          <enabled>TRUE</enabled>
          <duration>${e.frames}</duration>
          ${rate}
          <start>${start}</start>
          <end>${end}</end>
          <in>0</in>
          <out>${e.frames}</out>
          <alphatype>none</alphatype>
          <pixelaspectratio>square</pixelaspectratio>
          <anamorphic>FALSE</anamorphic>
          <file id="file-${n}">
            <name>${fileName}</name>
            <pathurl>${pathurl}</pathurl>
            ${rate}
            <duration>${e.frames}</duration>
            <timecode>
              ${rate}
              <string>00:00:00:00</string>
              <frame>0</frame>
              <displayformat>NDF</displayformat>
            </timecode>
            <media>
              <video>
                <samplecharacteristics>
                  ${rate}
                  <width>${WIDTH}</width>
                  <height>${HEIGHT}</height>
                  <anamorphic>FALSE</anamorphic>
                  <pixelaspectratio>square</pixelaspectratio>
                  <fielddominance>none</fielddominance>
                </samplecharacteristics>
              </video>
              <audio>
                <samplecharacteristics>
                  <depth>16</depth>
                  <samplerate>48000</samplerate>
                </samplecharacteristics>
                <channelcount>2</channelcount>
              </audio>
            </media>
          </file>
${links}
${logging}
          <labels><label2>Iris</label2></labels>
        </clipitem>`);

    const makeAudioItem = (channel) =>
`          <clipitem id="clipitem-${n}-${channel}" premiereChannelType="stereo">
            <masterclipid>masterclip-${n}</masterclipid>
            <name>${fileName}</name>
            <enabled>TRUE</enabled>
            <duration>${e.frames}</duration>
            ${rate}
            <start>${start}</start>
            <end>${end}</end>
            <in>0</in>
            <out>${e.frames}</out>
            <file id="file-${n}"/>
            <sourcetrack>
              <mediatype>audio</mediatype>
              <trackindex>${channel}</trackindex>
            </sourcetrack>
${links}
${logging}
            <colorinfo><lut/><lut1/><asc_sop/><asc_sat/><lut2/></colorinfo>
            <labels><label2>Iris</label2></labels>
          </clipitem>`;

    audioTrack1.push(makeAudioItem(1));
    audioTrack2.push(makeAudioItem(2));
  }

  return `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="4">
  <sequence id="sequence-1">
    <uuid>${randomUUID()}</uuid>
    <duration>${totalFrames}</duration>
    ${rate}
    <name>${xmlEsc(seqName)}</name>
    <media>
      <video>
        <format>
          <samplecharacteristics>
            ${rate}
            <width>${WIDTH}</width>
            <height>${HEIGHT}</height>
            <anamorphic>FALSE</anamorphic>
            <pixelaspectratio>square</pixelaspectratio>
            <fielddominance>none</fielddominance>
            <colordepth>24</colordepth>
          </samplecharacteristics>
        </format>
        <track TL.SQTrackShy="0" TL.SQTrackExpandedHeight="80" TL.SQTrackExpanded="0" MZ.TrackTargeted="1">
${videoItems.join('\n')}
        </track>
      </video>
      <audio>
        <numOutputChannels>2</numOutputChannels>
        <format>
          <samplecharacteristics>
            <depth>16</depth>
            <samplerate>48000</samplerate>
          </samplecharacteristics>
        </format>
        <outputs>
          <group>
            <index>1</index>
            <numchannels>1</numchannels>
            <downmix>0</downmix>
            <channel><index>1</index></channel>
          </group>
          <group>
            <index>2</index>
            <numchannels>1</numchannels>
            <downmix>0</downmix>
            <channel><index>2</index></channel>
          </group>
        </outputs>
        <track TL.SQTrackAudioKeyframeStyle="0" TL.SQTrackShy="0" TL.SQTrackExpandedHeight="41" TL.SQTrackExpanded="0" MZ.TrackTargeted="1" PannerCurrentValue="0.5" PannerIsInverted="true" PannerStartKeyframe="-91445760000000000,0.5,0,0,0,0,0,0" PannerName="Balance" currentExplodedTrackIndex="0" totalExplodedTrackCount="2" premiereTrackType="Stereo">
${audioTrack1.join('\n')}
          <enabled>TRUE</enabled>
          <locked>FALSE</locked>
          <outputchannelindex>1</outputchannelindex>
        </track>
        <track TL.SQTrackAudioKeyframeStyle="0" TL.SQTrackShy="0" TL.SQTrackExpandedHeight="41" TL.SQTrackExpanded="0" MZ.TrackTargeted="1" PannerCurrentValue="0.5" PannerIsInverted="true" PannerStartKeyframe="-91445760000000000,0.5,0,0,0,0,0,0" PannerName="Balance" currentExplodedTrackIndex="1" totalExplodedTrackCount="2" premiereTrackType="Stereo">
${audioTrack2.join('\n')}
          <enabled>TRUE</enabled>
          <locked>FALSE</locked>
          <outputchannelindex>2</outputchannelindex>
        </track>
      </audio>
    </media>
  </sequence>
</xmeml>
`;
}

function main() {
  const opts = parseArgs(process.argv);
  if (!existsSync(opts.plan)) {
    console.error(`Plan file not found: ${opts.plan}`);
    process.exit(1);
  }

  const rows = parseCsv(readFileSync(opts.plan, 'utf8'));
  if (rows.length < 2) {
    console.error('Plan file needs a header row + at least one clip row.');
    process.exit(1);
  }
  const header = rows[0].map((h) => h.toLowerCase());
  const idx = {
    streamer: header.indexOf('streamer'),
    moment: header.indexOf('moment'),
    clipUrl: header.indexOf('clip_url'),
  };
  const missing = ['streamer', 'moment', 'clip_url'].filter((k) => idx[k] === -1);
  if (missing.length) {
    console.error(`Plan header missing column(s): ${missing.join(', ')}. Expected streamer,moment,seconds,twitch_url,clip_url`);
    process.exit(1);
  }

  const clips = [];
  const errors = [];
  rows.slice(1).forEach((r, i) => {
    const line = i + 2;
    const streamer = (r[idx.streamer] || '').replace(/^@/, '').trim();
    const moment = (r[idx.moment] || '').trim();
    const clipUrl = (r[idx.clipUrl] || '').trim();
    if (!streamer || !moment || !clipUrl) {
      errors.push(`line ${line}: streamer, moment, and clip_url are required`);
      return;
    }
    clips.push({ streamer, moment, clipUrl });
  });
  if (errors.length) {
    console.error('Fix these rows first:\n' + errors.join('\n'));
    process.exit(1);
  }

  const clipsDir = path.join(opts.out, 'clips');
  const rawDir = path.join(opts.out, '.raw');
  mkdirSync(clipsDir, { recursive: true });
  mkdirSync(rawDir, { recursive: true });

  const entries = [];
  const failures = [];

  for (let i = 0; i < clips.length; i++) {
    const c = clips[i];
    const n = i + 1;
    const nn = String(n).padStart(2, '0');
    const streamerSlug = c.streamer.toLowerCase().replace(/[^a-z0-9]+/g, '') || 'clip';
    const fileName = `${nn}_${streamerSlug}_${slug(c.moment)}.mp4`;
    const outFile = path.join(clipsDir, fileName);

    try {
      if (opts.force || !existsSync(outFile)) {
        console.log(`[${nn}/${clips.length}] ${opts.force || !existsSync(outFile) ? 'fetching' : 'cached'} ${c.streamer} — ${c.moment}`);
        for (const f of readdirSync(rawDir)) {
          if (f.startsWith(`${nn}.`)) rmSync(path.join(rawDir, f), { force: true });
        }
        run('yt-dlp', [
          '--no-playlist', '--no-progress', '-f', 'mp4/best',
          '-o', path.join(rawDir, `${nn}.%(ext)s`), c.clipUrl,
        ], 180000);
        const downloaded = readdirSync(rawDir).filter((f) => f.startsWith(`${nn}.`) && !f.endsWith('.part'));
        if (downloaded.length === 0) throw new Error('yt-dlp produced no file');
        const rawFile = path.join(rawDir, downloaded[0]);

        run('ffmpeg', [
          '-y', '-hide_banner', '-loglevel', 'error', '-i', rawFile,
          '-vf', `scale=${WIDTH}:${HEIGHT}:force_original_aspect_ratio=decrease:flags=lanczos,pad=${WIDTH}:${HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=${FPS},format=yuv420p`,
          '-af', 'aresample=48000:async=1,loudnorm=I=-16:TP=-1.5:LRA=11',
          '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
          '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
          '-movflags', '+faststart', outFile,
        ], 600000);
        rmSync(rawFile, { force: true });
      }
      const { duration, frames } = probeVideo(outFile);
      entries.push({ index: n, streamer: c.streamer, moment: c.moment, file: fileName, path: outFile, duration, frames });
      console.log(`    ok ${fileName} (${duration.toFixed(2)}s, ${frames} frames)`);
    } catch (err) {
      failures.push(`clip ${n} (${c.streamer} — ${c.moment}): ${err.message}`);
      console.error(`    FAILED ${nn}: ${err.message}`);
    }
  }

  if (entries.length === 0) {
    console.error('No clips were prepared:\n' + failures.join('\n'));
    process.exit(1);
  }
  // Keep sequence numbering dense if something failed mid-way.
  entries.forEach((e, i) => { e.index = i + 1; });

  writeFileSync(path.join(opts.out, 'manifest.json'), JSON.stringify(entries, null, 2), 'utf8');

  const seqSlug = slug(opts.name, 40) || 'sequence';
  const roughcutPath = path.join(opts.out, `${seqSlug}_roughcut.mp4`);
  const roughcutTmp = path.join(opts.out, `.${seqSlug}_roughcut.tmp.mp4`);
  // Build the roughcut with the concat filter and lock every clip's audio to its exact video
  // frame count. The concat demuxer advances each file by its longest stream, and AAC clips run
  // ~0.08s longer than video, which inserts duplicating/gap frames at every cut and makes video
  // drift progressively behind audio (53 frames / ~0.9s over 16 clips). Trimming/padding each
  // audio segment to frames * (48000 / FPS) samples keeps every cut frame-accurate.
  const filterParts = [];
  const inputArgs = [];
  entries.forEach((e, i) => {
    const samples = Math.round(e.frames * (48000 / FPS));
    const dur = (e.frames / FPS).toFixed(6);
    inputArgs.push('-i', e.path);
    filterParts.push(`[${i}:v]fps=${FPS},trim=end_frame=${e.frames},setpts=PTS-STARTPTS[v${i}]`);
    filterParts.push(
      `[${i}:a]aresample=48000:async=1:first_pts=0,apad=whole_dur=${dur},atrim=end_sample=${samples},asetpts=PTS-STARTPTS[a${i}]`
    );
  });
  filterParts.push(
    entries.map((_, i) => `[v${i}][a${i}]`).join('') + `concat=n=${entries.length}:v=1:a=1[v][a]`
  );
  try {
    run('ffmpeg', [
      '-y', '-hide_banner', '-loglevel', 'error',
      ...inputArgs,
      '-filter_complex', filterParts.join(';'),
      '-map', '[v]', '-map', '[a]',
      '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-pix_fmt', 'yuv420p',
      '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
      '-movflags', '+faststart', roughcutTmp,
    ], 900000);
    renameSync(roughcutTmp, roughcutPath);
  } catch (err) {
    rmSync(roughcutTmp, { force: true });
    throw err;
  }

  const xmlPath = path.join(opts.out, `${seqSlug}_premiere.xml`);
  writeFileSync(xmlPath, buildPremiereXml(entries, opts.name), 'utf8');

  const totalSec = entries.reduce((acc, e) => acc + e.duration, 0);
  console.log('\nDone.');
  console.log(`  clips:    ${path.join(opts.out, 'clips')} (${entries.length} normalized MP4s)`);
  console.log(`  manifest: ${path.join(opts.out, 'manifest.json')}`);
  console.log(`  roughcut: ${roughcutPath} (${Math.floor(totalSec / 60)}:${String(Math.round(totalSec % 60)).padStart(2, '0')})`);
  console.log(`  premiere: ${xmlPath}`);
  if (failures.length) {
    console.error(`\n${failures.length} clip(s) failed:\n` + failures.join('\n'));
    process.exit(1);
  }
}

main();
