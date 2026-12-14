// Plain names for the official category codes. Codes we can't explain are shown as they are.
const BASE = {GM: 'General Merit', 1: 'Category 1', '2A': 'Category 2A', '2B': 'Category 2B', '3A': 'Category 3A', '3B': 'Category 3B',
  SC: 'Scheduled Caste', S1: 'Scheduled Caste, group 1', S2: 'Scheduled Caste, group 2', S3: 'Scheduled Caste, group 3',
  S4: 'Scheduled Caste, group 4', ST: 'Scheduled Tribe'}
const EXTRA = {G: '', K: 'Kannada medium', R: 'Rural', H: 'Kalyana Karnataka', KH: 'Kannada medium, Kalyana Karnataka', RH: 'Rural, Kalyana Karnataka', '': ''}

export function describeCategory(code, exam) {
  if (exam === 'COMEDK') return {label: {GM: 'General Merit', KKR: 'Kalyana Karnataka Region'}[code] || '', group: 'COMEDK'}
  const match = code.match(/^(GM|1|2A|2B|3A|3B|SC|S[1-4]|ST)(G|K|R|H|KH|RH)?$/)
  if (!match) return {label: '', group: 'Other seats'}
  const extra = EXTRA[match[2] || '']
  return {label: BASE[match[1]] + (extra ? ` (${extra})` : ''), group: BASE[match[1]].split(',')[0]}
}

/** [[group, [{code, text}]]] in the order the server sent them, with General Merit first. */
export function groupCategories(codes, historical, exam) {
  const groups = new Map()
  for (const code of codes) {
    const {label, group} = describeCategory(code, exam)
    const text = [code, label].filter(Boolean).join(' · ') + (historical.includes(code) ? ' (older code)' : '')
    groups.set(group, [...(groups.get(group) || []), {code, text}])
  }
  const other = groups.get('Other seats')
  if (other) { groups.delete('Other seats'); groups.set('Other seats', other) }
  return [...groups]
}
