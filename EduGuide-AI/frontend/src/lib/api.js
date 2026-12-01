const BASE = '/api/v1'
export async function api(path, options={}) {
  const config = {credentials:'include',...options,headers: options.body instanceof FormData?undefined:{'Content-Type':'application/json',...(options.headers||{})}}
  if (config.body && !(config.body instanceof FormData) && typeof config.body!=='string') config.body=JSON.stringify(config.body)
  let response
  try { response = await fetch(BASE+path,config) } catch { throw Error('Unable to reach the server. Check your connection.') }
  if (!response.ok) {
    let data={}
    try {data=await response.json()} catch {}
    const message=typeof data.detail==='string'?data.detail:Array.isArray(data.detail)?data.detail.map(x=>x.msg).join('; '):`Request failed (${response.status})`
    const error=Error(message); error.status=response.status; throw error
  }
  if (options.raw) return response
  return response.json()
}
export function formatDate(value){return value?new Date(value).toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'}):'—'}
export const rupees=n=> '₹'+Number(n||0).toLocaleString('en-IN')
export function initials(email){return (email||'E').charAt(0).toUpperCase()}


// Preserve exact fractional rank strings.
export function formatRank(value) {
  if (value === null || value === undefined) return 'Not available'
  const raw = String(value).trim()
  if (!/^\d+(?:\.\d+)?$/.test(raw)) return 'Not available'
  const [whole, fraction = ''] = raw.split('.')
  const integer = Number(whole).toLocaleString('en-IN', {
    maximumFractionDigits: 0
  })
  const decimal = fraction.replace(/0+$/, '')
  return integer + (decimal ? '.' + decimal : '')
}

export function validRank(value, exam) {
  const raw = String(value)
  if (!['KCET', 'COMEDK'].includes(exam)) return false

  const pattern = exam === 'KCET'
    ? /^\d{1,7}(?:\.\d{1,6})?$/
    : /^\d{1,7}$/

  return pattern.test(raw)
    && Number(raw) >= 1
    && Number(raw) <= 5000000
}
