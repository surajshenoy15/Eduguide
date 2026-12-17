// The only form in College Intelligence. It sits on the home page and on /predict, and leads straight
// to the payment screen.
import React, {useEffect, useMemo, useState} from 'react'
import {useNavigate} from 'react-router-dom'
import {ArrowRight} from 'lucide-react'
import LoadingScreen from '../../components/LoadingScreen'
import Picker from '../../components/Picker'
import {Button} from '../../components/UI'
import {api, validRank} from '../../lib/api'
import {groupCategories} from '../../lib/categories'
import {MAX_BRANCHES, branchInfo, branchOptions} from './branches'
import {EMPTY, loadDetails, payload, saveDetails} from './details'
import './start.css'

const MAX_CITIES = 5

/** Answers the server gave before, shown at once while a fresh copy loads. */
const remembered = key => { try { return JSON.parse(localStorage.getItem('eg_' + key)) } catch { return null } }
const remember = (key, value) => { try { localStorage.setItem('eg_' + key, JSON.stringify(value)) } catch { /* private mode */ } }
function useRemembered(key, path, choose, retry) {
  const [state, setState] = useState(() => ({key, data: key && remembered(key), status: 'loading'}))
  useEffect(() => {
    if (!key) return
    let active = true
    setState({key, data: remembered(key), status: 'loading'})
    api(path, {silent: true}).then(r => { const data = choose(r); remember(key, data); if (active) setState({key, data, status: 'ready'}) })
      .catch(() => { if (active) setState(old => ({...old, status: 'error'})) })
    return () => { active = false }
  }, [key, retry])
  return state.key === key ? state : {key, data: null, status: 'loading'}
}

function Choice({legend, name, options, value, onChange}) {
  return <fieldset className="sf-choice"><legend>{legend}</legend><div>{options.map(([v, text]) => <label key={v}>
    <input type="radio" name={name} checked={value === v} onChange={() => onChange(v)}/><span>{text}</span></label>)}</div></fieldset>
}

export default function StartForm() {
  const navigate = useNavigate()
  const [form, setForm] = useState(loadDetails)
  const [retry, setRetry] = useState(0)
  const [tried, setTried] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const set = patch => { setError(''); setForm(old => ({...old, ...patch})) }

  const places = useRemembered('places', '/predictions/simple/locations', r => r.locations || [], retry)
  const cats = useRemembered('categories_' + form.exam, '/predictions/simple/options?exam=' + form.exam,
    r => ({list: r.categories || [], old: r.historical_categories || []}), retry)
  const scope = form.category && `${form.exam}_${form.category}_${form.round_no}`
  const seats = useRemembered(scope && 'branches_' + scope,
    `/predictions/simple/options?exam=${form.exam}&category=${encodeURIComponent(form.category)}&round_no=${form.round_no}`,
    r => ({list: (r.branches || []).map(({value, label}) => ({value, label})), notice: r.category_notice || ''}), retry)

  const categories = useMemo(() => groupCategories(cats.data?.list || [], cats.data?.old || [], form.exam)
    .flatMap(([group, items]) => items.map(c => ({value: c.code, label: c.text, group}))), [cats.data, form.exam])
  const branches = useMemo(() => branchOptions(form.exam, scope ? seats.data?.list : null), [form.exam, scope, seats.data])
  const closed = form.branches.filter(b => branches.find(o => o.value === b)?.disabled)

  const problems = {
    rank: !String(form.rank).trim() ? 'Enter your rank'
      : validRank(String(form.rank).trim(), form.exam) ? ''
        : form.exam === 'COMEDK' ? 'Use a whole number, as on your rank card' : 'Use the rank on your rank card, such as 12345',
    category: form.category ? '' : 'Choose your category',
    branch: !form.branches.length ? 'Choose at least one branch' : '',
  }
  // This one shows straight away: it appears when the category or round changes after a branch was chosen.
  const branchClosed = closed.length ? `${closed.map(b => branchInfo(b).short).join(' and ')} has no seats for this category and round. Remove it or change the round.` : ''

  async function submit(e) {
    e.preventDefault()
    setTried(true)
    const first = Object.keys(problems).find(k => problems[k]) || (branchClosed && 'branch')
    if (first) { document.getElementById('sf-' + first)?.focus(); return }
    if (busy) return
    setBusy(true); setError('')
    try {
      const checked = await api('/predictions/simple/coverage', {method: 'POST', body: payload(form)})
      if (!checked.can_continue) {
        setError(form.locations.length
          ? 'No colleges in those cities offer this for your category and round. Remove the cities to look across Karnataka.'
          : checked.notice || 'We have no published closing ranks for this choice yet. Try another branch or round.')
        return
      }
      saveDetails({...form, rank: String(form.rank).trim(), found: checked.by_branch, draft: null})
      navigate('/unlock')
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }

  return <><form className="sf" onSubmit={submit} noValidate aria-label="Find colleges for your rank">
    <Choice legend="Exam" name="sf-exam" options={[['KCET', 'KCET'], ['COMEDK', 'COMEDK']]} value={form.exam}
      onChange={exam => set({...EMPTY, exam, round_no: form.round_no, rank: form.rank, branches: form.branches, locations: form.locations})}/>
    <Choice legend="Counselling round" name="sf-round" options={[[1, 'Round 1'], [2, 'Round 2'], [3, 'Round 3']]} value={form.round_no} onChange={round_no => set({round_no})}/>

    <div className={'pk' + (tried && problems.rank ? ' bad' : '')}>
      <label htmlFor="sf-rank">Your rank</label>
      <div className="pk-box sf-rank"><input id="sf-rank" type="text" inputMode={form.exam === 'KCET' ? 'decimal' : 'numeric'} autoComplete="off" placeholder="12345" value={form.rank}
        aria-invalid={Boolean(tried && problems.rank)} aria-describedby={tried && problems.rank ? 'sf-rank-e' : undefined}
        onChange={e => set({rank: e.target.value.replace(/[^\d.]/g, '')})}/></div>
      {tried && problems.rank && <small className="pk-error" id="sf-rank-e">{problems.rank}</small>}
    </div>
    <Picker id="sf-category" label="Category" placeholder="Search, such as GM or 2AG" options={categories} status={cats.status}
      value={form.category ? [form.category] : []} onChange={([category]) => set({category})} error={tried && problems.category}/>

    <Picker id="sf-branch" label="Branches" max={MAX_BRANCHES} placeholder="Search, such as CS and AIML" options={branches}
      value={form.branches} onChange={list => set({branches: list})} error={(tried && problems.branch) || branchClosed}
      hint={form.branches.length === 1 ? 'You can add a second branch. One report covers both.' : form.branches.length ? '' : 'Choose one or two.'}/>
    <Picker id="sf-places" label="Cities" optional max={MAX_CITIES} placeholder="Anywhere in Karnataka" status={places.status}
      options={(places.data || []).map(c => ({value: c, label: c}))} value={form.locations} onChange={locations => set({locations})}/>

    {(cats.status === 'error' && !categories.length) && <p className="sf-alert" role="alert">We couldn't load the categories.{' '}
      <button type="button" className="un-link" onClick={() => setRetry(n => n + 1)}>Try again</button></p>}
    {seats.data?.notice && scope && <p className="sf-note">{seats.data.notice}</p>}
    {error && <p className="sf-alert" role="alert">{error}</p>}
    <div className="sf-end"><Button type="submit" size="lg" loading={busy}>{busy ? 'Checking' : <>Find my colleges<ArrowRight size={18} aria-hidden="true"/></>}</Button>
      <p>Free to check. No sign-in needed.</p></div>
  </form>
  {busy && <LoadingScreen title="Finding your colleges" steps={['Reading five years of closing ranks', 'Matching your rank and category', `Checking ${form.branches.length > 1 ? 'both branches' : 'your branch'}${form.locations.length ? ' in your cities' : ''}`]}/>}</>
}
