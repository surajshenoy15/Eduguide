import {formatRank} from '../../lib/api'

export const MAX_LIST = 20
export const MAX_COMPARE = 3
export const ASK_COMPARE = 'Which of these suits me better?'

export const GROUPS = ['Safer', 'Target', 'Reach', 'Long shot']
/** 'Long shot' -> 'g-long', used for the filled, half-filled and outlined dots. */
export const bandClass = band => 'g-' + band.toLowerCase().split(' ')[0]
export const GROUP_COPY = {
  Safer: {help: 'The cutoff is comfortably beyond your rank. Keep at least two of these.', short: 'Comfortably within your rank'},
  Target: {help: 'The cutoff is close to your rank. These are realistic first choices.', short: 'Close match for your rank'},
  Reach: {help: 'These closed before your rank. List them on top: trying costs you nothing lower down.', short: 'Possible if cutoffs move your way'},
  'Long shot': {help: 'These closed well before your rank. Add one only if you would love to get it.', short: 'Closed well before your rank'},
}

export const fmt = value => (value == null || value === '' ? '' : formatRank(value))

/** A recommendation as the workspace uses it. Names and bands come from the server, shared with the PDF. */
export function toSeat(item) {
  const d = item.display || {}
  return {
    id: item.programme_id, code: d.code || item.college_code || '', college: d.college || item.college || 'College',
    campus: d.campus || '', city: d.city || item.city || '', branch: d.branch || item.branch || '',
    last: d.last_cutoff ?? item.closing_rank ?? null, year: d.last_year ?? item.year ?? null, round: item.round || '',
    facts: d.facts || {}, preference: item.preference || null,
    estimate: d.estimate ?? null, low: item.estimate_low ?? null, high: item.estimate_high ?? null, cutoff: d.cutoff ?? null, band: GROUPS.includes(d.band) ? d.band : 'Reach',
    history: (item.historical_observations || []).map(h => ({year: h.year, round: h.round, rank: h.closing_rank}))
      .sort((a, b) => b.year - a.year || b.round - a.round),
  }
}

/** Safer and Target: most sought-after first. Reach: the closest to the rank first. */
export const inGroup = (seats, band) => seats.filter(s => s.band === band)
  .sort((a, b) => (band === 'Reach' || band === 'Long shot' ? (b.cutoff || 0) - (a.cutoff || 0) : (a.cutoff || 0) - (b.cutoff || 0)))

const norm = v => String(v || '').toUpperCase().replace(/[^A-Z0-9]/g, '')
const SMALL = new Set(['OF', 'AND', 'THE', 'FOR', 'IN', 'AT'])
/** Match a name, code, city, branch or short name such as RVCE. */
const acronyms = text => {
  const words = String(text || '').toUpperCase().split(/[^A-Z0-9]+/).filter(Boolean)
  return [words, words.filter(w => !SMALL.has(w))].flatMap(list => [list.map(w => w[0]).join(''), list.map((w, i) => (i === 0 ? w : w[0])).join('')])
}
/** Every word of the search must match: "BMS AIML", "rvce cse", "E048", "mysore ece" all work. */
export function matches(seat, query) {
  const q = norm(query)
  if (!q) return true
  const fields = [seat.college, seat.campus, seat.code, seat.branch, seat.city].map(norm)
  if (fields.some(f => f.includes(q))) return true
  const shortCollege = acronyms(seat.college), shortBranch = acronyms(seat.branch)
  return String(query).split(/\s+/).map(norm).filter(Boolean).every(w =>
    fields.some(f => f.includes(w)) || shortCollege.some(a => a.startsWith(w)) || shortBranch.some(a => a.includes(w)))
}

export const rupee = n => '₹' + Number(n).toLocaleString('en-IN')
export const lakh = n => '₹' + (Number(n) / 100000).toFixed(2).replace(/\.?0+$/, '') + ' lakh'

/** "10,500 to 15,800", or nothing when the report was made before ranges existed. */
export const range = s => (s.low != null && s.high != null ? `${fmt(s.low)} to ${fmt(s.high)}` : '')

export const placeOf = seat => [seat.code && 'Code ' + seat.code, seat.campus, seat.city].filter(Boolean).join(' · ')

/** Your rank against a published closing rank. */
export const against = (rank, closing) => (closing == null ? 'No published closing rank' : Number(rank) <= Number(closing) ? 'Your rank is inside it' : 'Your rank is after it')

/** What the assistant receives when a student asks about the seats being compared. */
export const compareContext = (report, seats) => ({
  exam: report.exam, rank: Number(report.rank), category: report.category,
  seats: seats.map(s => ({college: s.college.slice(0, 160), code: String(s.code).slice(0, 20), branch: s.branch.slice(0, 160), city: s.city.slice(0, 80),
    last_cutoff: s.last == null ? null : Number(s.last), last_year: s.year, estimate: s.estimate == null ? null : Number(s.estimate), band: s.band,
    nirf: s.facts.nirf?.band || null, median_salary: s.facts.placement?.median_inr || null, placed_percent: s.facts.placement?.placed_percent || null,
    annual_fee: s.facts.fee?.annual_inr || null})),
})

/** Save a file returned by the API. */
export async function saveFile(response, fallback) {
  const blob = await response.blob()
  if (!blob.size) throw Error('The PDF came back empty. Please try again.')
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = (response.headers.get('content-disposition') || '').match(/filename="([^"]+)"/)?.[1] || fallback
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}
