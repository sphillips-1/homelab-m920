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
      const { search } = await graphql(`
        query FindSeries($query: String!) {
          search(query: $query, query_type: "series", per_page: 8) { ids }
        }`, { query: name.replace(/\s+/g, ' ') });
      const ids = (search.ids ?? []).map(Number).filter(id => Number.isSafeInteger(id) && id > 0 && id <= 2147483647);
      if (ids.length === 0) return [];
      const { series } = await graphql(`
        query SeriesDetails($ids: [Int!]!) {
          series(where: {id: {_in: $ids}}) {
            id name slug author { name }
          }
        }`, { ids });
      const byId = new Map(series.map(item => [item.id, item]));
      return [...new Set(ids)].filter(id => byId.has(id)).map(id => {
        const item = byId.get(id);
        return { id, name: item.name, slug: item.slug, author: item.author?.name };
      });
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
            book { id title release_date contributions { author { name } } }
          }
        }`, { id });
      return volumes.filter(item => item.book?.title).map(item => ({
        position: item.position,
        work: 'hardcover:' + item.book.id,
        title: item.book.title,
        author: item.book.contributions?.[0]?.author?.name ?? '',
        releaseDate: item.book.release_date ?? null
      }));
    }
  };
}
