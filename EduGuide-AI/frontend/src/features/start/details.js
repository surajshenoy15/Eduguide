// The student's answers, kept for this browser tab between the form and the payment screen.
const KEY = 'eduguide_start_v2'
export const EMPTY = {exam: 'KCET', round_no: 1, rank: '', category: '', branches: [], locations: []}

export function loadDetails() {
  try {
    const saved = {...EMPTY, ...JSON.parse(sessionStorage.getItem(KEY) || '{}')}
    return Array.isArray(saved.branches) && Array.isArray(saved.locations) ? saved : {...EMPTY}
  } catch { return {...EMPTY} }
}
export function saveDetails(details) {
  try { sessionStorage.setItem(KEY, JSON.stringify(details)) } catch { /* private mode */ }
}
export const clearDetails = () => { try { sessionStorage.removeItem(KEY) } catch { /* private mode */ } }

export const place = d => (d.locations.length ? d.locations.join(', ') : 'Anywhere in Karnataka')
export const payload = d => ({exam: d.exam, rank: String(d.rank).trim(), category: d.category, branch: d.branches[0],
  ...(d.branches[1] ? {second_branch: d.branches[1]} : {}), round_no: d.round_no, location: d.locations.length ? d.locations.join(', ') : 'Any'})
