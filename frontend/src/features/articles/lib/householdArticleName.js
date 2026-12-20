// The canonical article name is a display fallback, never an implicit override.
export function canonicalHouseholdArticleName(article = {}) {
  return String(article.article_name || article.name || '').trim()
}

export function householdNameFieldValue(article = {}) {
  return String(article.custom_name || '').trim() || canonicalHouseholdArticleName(article)
}

export function householdNameOverride(value, article = {}) {
  const name = String(value || '').trim()
  return name === canonicalHouseholdArticleName(article) ? '' : name
}
