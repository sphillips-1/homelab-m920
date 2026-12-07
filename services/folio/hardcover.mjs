const endpoint = 'https://api.hardcover.app/v1/graphql';

export function hardcoverCatalog(token, fetchRequest = fetch) {
  const credential = token?.trim().replace(/^Bearer\s+/i, '');
  const cache = new Map();

  async function graphql(query, variables) {
    const key = JSON.stringify([query, variables]);
    const cached = cache.get(key);
    if (cached && cached.expires > Date.now()) return cached.result;

    const result = (async () => {
      const response = await fetchRequest(endpoint, {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + credential, 'Content-Type': 'application/json' },
        body: JSON.stringify({ query, variables }),
        signal: AbortSignal.timeout(5000)
      });
      if (!response.ok) throw new Error('Hardcover request failed');
      const { data, errors } = await response.json();
      if (!data || errors?.length) throw new Error('Hardcover query failed');
      return data;
    })();
    cache.delete(key);
    if (cache.size >= 100) cache.delete(cache.keys().next().value);
    cache.set(key, { result, expires: Date.now() + 300000 });
    try {
      return await result;
    } catch (problem) {
      if (cache.get(key)?.result === result) cache.delete(key);
      throw problem;
    }
  }

  return {
    enabled: Boolean(credential),
    async search(name) {
      const normalized = name.replace(/\s+/g, ' ');
      const escapePattern = value => value.replace(/[\\%_]/g, '\\$&');
      const phrase = normalized.replace(/^the /i, '');
      const { exact, matches } = await graphql(`
        query FindSeries($exact: String!, $pattern: String!) {
          exact: series(where: {name: {_ilike: $exact}}, limit: 8) {
            id name slug author { name }
          }
          matches: series(where: {name: {_ilike: $pattern}}, order_by: {name: asc, id: asc}, limit: 8) {
            id name slug author { name }
          }
        }`, { exact: escapePattern(normalized), pattern: '%' + escapePattern(phrase) + '%' });
      const series = new Map();
      for (const item of [...exact, ...matches]) {
        series.set(item.id, { id: item.id, name: item.name, slug: item.slug, author: item.author?.name });
      }
      return [...series.values()].slice(0, 8);
    },
    async volumes(id) {
      const { book_series: volumes } = await graphql(`
        query SeriesVolumes($id: Int!) {
          book_series(
            where: {series_id: {_eq: $id}, compilation: {_eq: false},
                    book: {canonical_id: {_is_null: true}, is_partial_book: {_eq: false}}},
            order_by: {position: asc_nulls_last}
          ) {
            position
            book { title }
          }
        }`, { id });
      return volumes.filter(item => item.book?.title).map(item => ({
        position: item.position,
        title: item.book.title
      }));
    }
  };
}
