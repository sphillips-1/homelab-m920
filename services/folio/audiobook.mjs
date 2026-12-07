import { execFile } from 'node:child_process';
import { stat } from 'node:fs/promises';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const cache = new Map();
const probeSlots = Array.from({ length: 4 }, () => Promise.resolve());
let nextSlot = 0;

async function metadata(name, mediaPath) {
  try {
    const path = await mediaPath(name);
    const { size, mtimeMs, ctimeMs } = await stat(path);
    const signature = [size, mtimeMs, ctimeMs].join(':');
    const cached = cache.get(path);
    if (cached?.signature === signature) return cached.result;
    const slot = nextSlot++ % probeSlots.length;
    const result = probeSlots[slot].then(async () => {
      const { stdout } = await exec('ffprobe', [
        '-v', 'error', '-show_entries', 'format=duration:chapter=start_time,end_time:chapter_tags=title',
        '-of', 'json', path
      ], { timeout: 5000, windowsHide: true });
      return JSON.parse(stdout);
    }).catch(problem => {
      if (problem.killed && cache.get(path)?.result === result) cache.delete(path);
      return {};
    });
    probeSlots[slot] = result;
    cache.set(path, { signature, result });
    if (cache.size > 4096) cache.delete(cache.keys().next().value);
    return result;
  } catch {
    return {};
  }
}

export async function audiobookChapters(files, mediaPath) {
  const chapters = [];
  for (let offset = 0; offset < files.length; offset += 16) {
    const batch = await Promise.all(files.slice(offset, offset + 16).map(name => metadata(name, mediaPath)));
    batch.forEach((info, index) => {
      const file = offset + index;
      const duration = Number(info.format?.duration);
      const embedded = (info.chapters ?? []).map(chapter => ({
        file,
        start: Number(chapter.start_time),
        end: Number(chapter.end_time),
        title: chapter.tags?.title?.trim()
      })).filter(chapter => Number.isFinite(chapter.start) && Number.isFinite(chapter.end) &&
        chapter.start >= 0 && chapter.end > chapter.start && (!duration || chapter.start < duration))
        .sort((a, b) => a.start - b.start);
      chapters.push(...(embedded.length ? embedded : [{
        file, start: 0, end: Number.isFinite(duration) && duration > 0 ? duration : null
      }]));
    });
  }
  return chapters.map((chapter, index) => ({ ...chapter, title: chapter.title || 'Chapter ' + (index + 1) }));
}
