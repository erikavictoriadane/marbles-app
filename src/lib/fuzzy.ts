export interface FuzzyMatchResult {
  score: number;
  indices: number[];
}

export interface FuzzyItemResult {
  item: string;
  score: number;
  indices: number[];
}

function isWordBoundary(text: string, index: number): boolean {
  if (index === 0) return true;
  const prev = text[index - 1];
  return prev === " " || prev === "-" || prev === "_" || prev === ".";
}

/**
 * Score a candidate string against a query using exact, prefix, substring,
 * word-boundary, and ordered subsequence matching. Returns null if not matched.
 */
export function fuzzyMatch(query: string, candidate: string): FuzzyMatchResult | null {
  const trimmedQuery = query.trim();
  if (!trimmedQuery) {
    return { score: 0, indices: [] };
  }

  const lowerQuery = trimmedQuery.toLowerCase();
  const lowerCandidate = candidate.toLowerCase();

  if (lowerCandidate === lowerQuery) {
    return {
      score: 10_000 - candidate.length,
      indices: Array.from({ length: candidate.length }, (_, idx) => idx),
    };
  }

  if (lowerCandidate.startsWith(lowerQuery)) {
    return {
      score: 5_000 - (candidate.length - trimmedQuery.length),
      indices: Array.from({ length: trimmedQuery.length }, (_, idx) => idx),
    };
  }

  const substringIdx = lowerCandidate.indexOf(lowerQuery);
  if (substringIdx !== -1) {
    const boundaryBonus = isWordBoundary(lowerCandidate, substringIdx) ? 1_000 : 0;
    return {
      score: 2_500 + boundaryBonus - substringIdx * 10 - (candidate.length - trimmedQuery.length),
      indices: Array.from({ length: trimmedQuery.length }, (_, offset) => substringIdx + offset),
    };
  }

  // Ordered subsequence match with gap penalties and consecutive/boundary bonuses
  const indices: number[] = [];
  let searchPos = 0;
  let score = 500;
  let consecutive = 0;

  for (let qIdx = 0; qIdx < lowerQuery.length; qIdx += 1) {
    const ch = lowerQuery[qIdx];
    const foundIdx = lowerCandidate.indexOf(ch, searchPos);
    if (foundIdx === -1) {
      return null;
    }

    if (indices.length > 0 && foundIdx === indices[indices.length - 1] + 1) {
      consecutive += 1;
      score += 45 + consecutive * 15;
    } else {
      consecutive = 0;
      const gap = indices.length > 0 ? foundIdx - indices[indices.length - 1] - 1 : foundIdx;
      score -= gap * 6;
    }

    if (isWordBoundary(lowerCandidate, foundIdx)) {
      score += 55;
    }

    indices.push(foundIdx);
    searchPos = foundIdx + 1;
  }

  score -= candidate.length - trimmedQuery.length;
  return { score, indices };
}

/**
 * Filter and rank items against a query. Empty queries return all items in order.
 */
export function fuzzyFilter(items: string[], query: string): FuzzyItemResult[] {
  const trimmed = query.trim();
  if (!trimmed) {
    return items.map((item) => ({ item, score: 0, indices: [] }));
  }

  const results: FuzzyItemResult[] = [];
  for (const item of items) {
    const match = fuzzyMatch(trimmed, item);
    if (match) {
      results.push({ item, score: match.score, indices: match.indices });
    }
  }

  results.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return a.item.localeCompare(b.item);
  });

  return results;
}
