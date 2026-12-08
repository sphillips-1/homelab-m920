import { extname } from 'node:path';
import { mediaTypes } from './media-types.mjs';

export const extensions = format => Object.keys(mediaTypes).filter(ext =>
  (mediaTypes[ext].startsWith('audio/') ? 'audio' : 'ebook') === format).map(ext => ext.slice(1));
export const words = value => String(value ?? '').normalize('NFKD').replace(/\p{M}/gu, '')
  .toLowerCase().match(/[\p{L}\p{N}]+/gu)?.join(' ') ?? '';
const contains = (value, phrase) => Boolean(phrase) && (' ' + value + ' ').includes(' ' + phrase + ' ');

export function profiles(db, error) {
  db.exec('CREATE TABLE IF NOT EXISTS release_profiles (format TEXT PRIMARY KEY, settings TEXT NOT NULL)');
  const get = format => ({
    language: '', formats: extensions(format), minBytes: 0, maxBytes: 0, preferred: [],
    ...JSON.parse(db.prepare('SELECT settings FROM release_profiles WHERE format=?').get(format)?.settings ?? '{}')
  });
  function save(format, { language, formats, minBytes, maxBytes, preferred }) {
    if (!['ebook', 'audio'].includes(format) || typeof language !== 'string' || !/^(?:[a-z]{2,3}(?:-[a-z]{2})?)?$/i.test(language) ||
        !Array.isArray(formats) || !formats.length || !formats.every(ext => extensions(format).includes(ext)) ||
        ![minBytes, maxBytes].every(n => Number.isSafeInteger(n) && n >= 0) || (maxBytes && maxBytes < minBytes) ||
        !Array.isArray(preferred) || preferred.length > 30 ||
        !preferred.every(term => typeof term === 'string' && term.length <= 80 && words(term))) {
      throw error(400, 'Enter valid language, extensions, byte limits and preferred terms.');
    }
    const settings = { language: language.toLowerCase(), formats: [...new Set(formats)], minBytes, maxBytes, preferred: [...new Set(preferred.map(words))] };
    db.prepare('INSERT OR REPLACE INTO release_profiles VALUES (?,?)').run(format, JSON.stringify(settings));
    return settings;
  }
  return { get, save };
}

const languageNames = new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' });
function languageTerms(code) {
  if (!code) return [];
  const language = new Intl.Locale(code).language;
  return [language, words(languageNames.of(language))].filter(Boolean);
}

export function rank(title, releases, profile) {
  const formats = extensions(title.format);
  const allFormats = [...extensions('ebook'), ...extensions('audio')];
  const languages = languageTerms(profile.language);
  const ranked = releases.map(release => {
    const name = words(release.title);
    const hinted = allFormats.filter(ext => contains(name, ext));
    const declared = (release.language ?? '').toLowerCase().trim();
    let language = words(declared);
    if (/^[a-z]{2,3}(?:-[a-z]{2})?$/.test(declared)) [language] = languageTerms(declared);
    const titleName = words(title.title);
    const authorName = words(title.author);
    const authorMatch = contains(name, authorName);
    const exactTitle = name === titleName || name === titleName + ' ' + hinted.join(' ');
    const rules = [
      { name: 'Title and author', passed: contains(name, titleName) && (authorMatch || exactTitle || !authorName) },
      { name: 'Language', passed: !languages.length || (language ? languages.includes(language) : languages.some(term => term.length > 3 && contains(name, term))) },
      { name: 'File format', passed: hinted.length ? hinted.some(ext => profile.formats.includes(ext)) :
        profile.formats.length === formats.length },
      { name: 'Size', passed: (!profile.minBytes && !profile.maxBytes) || (release.size > 0 &&
        release.size >= profile.minBytes && (!profile.maxBytes || release.size <= profile.maxBytes)) }
    ];
    const preferred = profile.preferred.filter(term => contains(name, term));
    return { ...release, eligible: rules.every(rule => rule.passed), rules, preferred,
      score: preferred.length, authorMatch };
  }).sort((a, b) => Number(b.eligible) - Number(a.eligible) || b.score - a.score ||
    Number(b.authorMatch) - Number(a.authorMatch) || b.seeders - a.seeders || a.title.localeCompare(b.title));
  let position = 0;
  return ranked.map(release => ({ ...release, rank: release.eligible ? ++position : null }));
}

export function matchFiles(title, candidates, profile) {
  const files = candidates.filter(file => extensions(title.format).includes(extname(file).slice(1).toLowerCase()));
  const name = words(title.title);
  const identified = files.filter(file => contains(words(file), name) &&
    profile.formats.includes(extname(file).slice(1).toLowerCase()));
  if (title.format === 'ebook') return files.length === 1 && identified.length === 1 ? identified : [];
  if (!files.length || identified.length !== files.length) return [];
  if (files.length > 1) {
    const folders = new Set(files.map(file => file.slice(0, file.lastIndexOf('/'))));
    const tracks = files.map(file => {
      const stem = words(file.split('/').pop().replace(/\.[^.]+$/, ''));
      return /^(?:(?:chapter|part|track|disc|cd) )?(\d+)(?: |$)/.exec(stem)?.[1] ??
        /(?:chapter|part|track) (\d+)$/.exec(stem)?.[1];
    });
    if (folders.size !== 1 || tracks.some(track => track === undefined) ||
        new Set(tracks.map(Number)).size !== files.length) return [];
  }
  return files;
}
