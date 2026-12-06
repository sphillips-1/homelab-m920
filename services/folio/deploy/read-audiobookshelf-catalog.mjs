import { DatabaseSync } from 'node:sqlite';

const catalog = new DatabaseSync(process.argv[2] ?? '/catalog/absdatabase.sqlite', { readOnly: true });
catalog.exec('PRAGMA busy_timeout = 5000');
const rows = catalog.prepare(`
  SELECT i.id, b.title, b.audioFiles,
    (SELECT group_concat(a.name, ', ')
       FROM bookAuthors ba JOIN authors a ON a.id = ba.authorId
      WHERE ba.bookId = b.id) AS author
  FROM libraryItems i JOIN books b ON b.id = i.mediaId
  WHERE i.mediaType = 'book' AND i.path LIKE '/audiobooks/%'
    AND NOT coalesce(i.isMissing, 0) AND NOT coalesce(i.isInvalid, 0)
    AND json_valid(b.audioFiles) AND json_array_length(b.audioFiles) > 0
  ORDER BY i.id
`).all();
const books = rows.map(row => ({
  id: row.id,
  title: row.title,
  author: row.author ?? '',
  tracks: JSON.parse(row.audioFiles).map(track => ({
    path: track.metadata?.path,
    excluded: Boolean(track.exclude)
  }))
}));
catalog.close();
process.stdout.write(JSON.stringify(books));
